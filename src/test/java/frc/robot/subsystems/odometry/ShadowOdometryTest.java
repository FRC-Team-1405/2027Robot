package frc.robot.subsystems.odometry;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

import org.junit.jupiter.api.Test;

import frc.robot.subsystems.odometry.ShadowEstimator.Model;

/**
 * The shadows against a simulated robot whose truth is known: wheels that read 5% long, an IMU with a bias and
 * noise, cameras with noise and latency. Checks the physics the odometry docs claim, in code.
 */
class ShadowOdometryTest {
    static final double DT = 0.02;

    /** Truth: drive a 1.5 m-radius circle at `speed`, heading turning at a constant rate. */
    static final class Sim {
        final double speed, radius = 1.5, turnRate = 0.6;
        final double wheelScale, imuBias, imuNoise, camNoise, camLatency, camPeriod;
        final Random rng = new Random(7);
        final ShadowOdometry bank = new ShadowOdometry();
        final ArrayDeque<double[]> inFlight = new ArrayDeque<>();
        double t = 0, lastCam = -1;
        final Map<Model, List<double[]>> gapDrift = new EnumMap<>(Model.class);
        final Map<Model, List<Double>> fullErr = new EnumMap<>(Model.class);
        boolean slip = false;

        Sim(double speed, double wheelScale, double imuBias, double imuNoise, double camNoise, double camLatency,
                double camHz) {
            this.speed = speed;
            this.wheelScale = wheelScale;
            this.imuBias = imuBias;
            this.imuNoise = imuNoise;
            this.camNoise = camNoise;
            this.camLatency = camLatency;
            this.camPeriod = 1.0 / camHz;
            for (Model m : Model.values()) {
                gapDrift.put(m, new ArrayList<>());
                fullErr.put(m, new ArrayList<>());
            }
        }

        double[] truth(double tt) {      // x, y, vx, vy, ax, ay, heading
            double w = speed / radius, a = w * tt;
            return new double[] {radius * Math.cos(a), radius * Math.sin(a), -speed * Math.sin(a), speed * Math.cos(a),
                    -speed * w * Math.cos(a), -speed * w * Math.sin(a), turnRate * tt};
        }

        void run(double seconds) {
            double[] prev = truth(t);
            while (t < seconds) {
                t += DT;
                double[] s = truth(t);
                double h = s[6], hm = 0.5 * (prev[6] + h);
                // field -> robot frame
                double fdx = (s[0] - prev[0]) * wheelScale, fdy = (s[1] - prev[1]) * wheelScale;
                double rdx = Math.cos(hm) * fdx + Math.sin(hm) * fdy, rdy = -Math.sin(hm) * fdx + Math.cos(hm) * fdy;
                double rvx = (Math.cos(h) * s[2] + Math.sin(h) * s[3]) * wheelScale;
                double rvy = (-Math.sin(h) * s[2] + Math.cos(h) * s[3]) * wheelScale;
                double rax = Math.cos(h) * s[4] + Math.sin(h) * s[5] + imuBias + imuNoise * rng.nextGaussian();
                double ray = -Math.sin(h) * s[4] + Math.cos(h) * s[5] + imuNoise * rng.nextGaussian();
                bank.step(t, h, turnRate, rdx, rdy, rvx, rvy, rax, ray, slip);

                if (t - lastCam >= camPeriod) {
                    lastCam = t;
                    inFlight.add(new double[] {t, s[0] + camNoise * rng.nextGaussian(),
                            s[1] + camNoise * rng.nextGaussian(), h});
                }
                while (!inFlight.isEmpty() && inFlight.peek()[0] + camLatency <= t + 1e-9) {
                    double[] z = inFlight.poll();
                    bank.addVision(z[0], z[1], z[2], z[3], 0.05, slip);
                }
                for (Model m : Model.values()) {
                    double[] ev = bank.gappedEvents(m);
                    for (int i = 0; i + 2 < ev.length; i += 3) gapDrift.get(m).add(new double[] {ev[i], ev[i + 1]});
                    ShadowEstimator e = bank.full(m);
                    if (t > 3 && e.initialized()) fullErr.get(m).add(Math.hypot(e.x() - s[0], e.y() - s[1]));
                }
                prev = s;
            }
        }

        double meanDrift(Model m, double gapLo, double gapHi) {
            double sum = 0;
            int n = 0;
            for (double[] d : gapDrift.get(m)) {
                if (d[1] >= gapLo && d[1] < gapHi) {
                    sum += d[0];
                    n++;
                }
            }
            return n == 0 ? Double.NaN : sum / n;
        }

        double meanFullErr(Model m) {
            return fullErr.get(m).stream().mapToDouble(Double::doubleValue).average().orElse(Double.NaN);
        }
    }

    @Test
    void gapScheduleCyclesThroughEachGap() {
        // 1.5 s open, 0.25 s shut, 1.5 open, 0.5 shut, 1.5 open, 1.0 shut, 1.5 open, 2.0 shut; cycle 9.75 s
        assertTrue(ShadowOdometry.visionOpenAt(0.1));
        assertFalse(ShadowOdometry.visionOpenAt(1.6));
        assertTrue(ShadowOdometry.visionOpenAt(1.8));
        assertFalse(ShadowOdometry.visionOpenAt(3.5));
        assertFalse(ShadowOdometry.visionOpenAt(9.0));
        assertTrue(ShadowOdometry.visionOpenAt(9.8));
    }

    @Test
    void perfectSensorsAgreeWithTruth() {
        Sim sim = new Sim(2.0, 1.0, 0.0, 0.0, 0.0, 0.04, 30);
        sim.run(20);
        assertTrue(sim.meanFullErr(Model.WHEELS) < 0.01, "wheels " + sim.meanFullErr(Model.WHEELS));
        assertTrue(sim.meanFullErr(Model.VISION_IMU) < 0.01, "imu " + sim.meanFullErr(Model.VISION_IMU));
        // with perfect wheels, a 2 s blackout costs nothing
        assertTrue(sim.meanDrift(Model.WHEELS, 1.5, 3) < 0.01);
    }

    @Test
    void driftOverGapsMatchesThePhysics() {
        // Realistic-ish: wheels 5% long, IMU 0.1 m/s^2 bias (~0.6 deg of tilt) and 0.3 m/s^2 noise, cameras 2 cm,
        // 40 ms late, 30 Hz.
        Sim sim = new Sim(2.0, 1.05, 0.1, 0.3, 0.02, 0.04, 30);
        sim.run(60);
        double hold1 = sim.meanDrift(Model.VISION_HOLD, 0.9, 1.5);
        double wheels1 = sim.meanDrift(Model.WHEELS, 0.9, 1.5);
        double imu1 = sim.meanDrift(Model.VISION_IMU, 0.9, 1.5);
        double cv1 = sim.meanDrift(Model.VISION_CV, 0.9, 1.5);
        double hold2 = sim.meanDrift(Model.VISION_HOLD, 1.9, 3);
        double wheels2 = sim.meanDrift(Model.WHEELS, 1.9, 3);
        double imu2 = sim.meanDrift(Model.VISION_IMU, 1.9, 3);
        System.out.printf("1 s gap: hold %.3f  cv %.3f  wheels %.3f  imu %.3f%n", hold1, cv1, wheels1, imu1);
        System.out.printf("2 s gap: hold %.3f  wheels %.3f  imu %.3f%n", hold2, wheels2, imu2);
        // Doing nothing: the robot has driven ~2 m (on a circle) by the end of a 1 s gap.
        assertTrue(hold1 > 1.0);
        // Wheels: 5% of the path, ~10 cm per second of driving.
        assertEquals(0.10, wheels1, 0.05);
        // Better than nothing by far, and the IMU stays within tens of cm over 1 s ...
        assertTrue(imu1 < 0.4 * hold1);
        // ... but grows faster than linearly with the gap (double integration); wheels grow linearly.
        assertTrue(imu2 / imu1 > wheels2 / wheels1);
    }

    @Test
    void slipDetectorFiresOnlyAfterMinDurationAndHolds() {
        SlipDetector d = new SlipDetector();
        d.update(0.00, 1.0, 0, 0);
        assertFalse(d.active());
        d.update(0.02, 6.0, 0, 0);
        assertFalse(d.active(), "one loop over is noise");
        d.update(0.04, 6.0, 0, 0);
        d.update(0.06, 6.0, 0, 0);
        assertTrue(d.active());
        assertEquals(SlipDetector.ACCEL, d.reasons());
        d.update(0.08, 1.0, 0, 0);
        assertFalse(d.active());
        assertTrue(d.recent());
        d.update(0.70, 1.0, 0, 0);
        assertFalse(d.recent());
        assertEquals(1, d.events());
        d.update(0.72, Double.NaN, -50, Double.NaN);
        d.update(0.76, Double.NaN, -50, Double.NaN);
        assertEquals(SlipDetector.YAW, d.reasons());
    }

    @Test
    void rigidFitAndModuleResidual() {
        double[] mx = {0.3, 0.3, -0.3, -0.3}, my = {0.3, -0.3, 0.3, -0.3};
        double vx = 1.2, vy = -0.4, w = 2.0;
        double[] sp = new double[4], an = new double[4];
        for (int i = 0; i < 4; i++) {
            double ex = vx - w * my[i], ey = vy + w * mx[i];
            sp[i] = Math.hypot(ex, ey);
            an[i] = Math.atan2(ey, ex);
        }
        double[] fit = SlipDetector.rigidFit(mx, my, sp, an);
        assertEquals(vx, fit[0], 1e-9);
        assertEquals(vy, fit[1], 1e-9);
        assertEquals(w, fit[2], 1e-9);
        assertEquals(0.0, SlipDetector.moduleResidual(mx, my, sp, an, fit[0], fit[1], fit[2]), 1e-9);
        sp[0] += 1.0;   // one wheel spinning 1 m/s faster than the robot moves
        double[] f2 = SlipDetector.rigidFit(mx, my, sp, an);
        assertTrue(SlipDetector.moduleResidual(mx, my, sp, an, f2[0], f2[1], f2[2]) > SlipDetector.MODULE_RESIDUAL_MPS * 0.8);
    }

    @Test
    void lateVisionIsComparedWithThePastNotThePresent() {
        ShadowEstimator e = new ShadowEstimator(Model.WHEELS, "w");
        ShadowEstimator.Step s = new ShadowEstimator.Step();
        e.correct(0.0, 0.0, 0.0, 0.05, false);       // seed at origin
        for (int k = 1; k <= 10; k++) {              // drive +x at 2 m/s for 0.2 s
            s.t = k * DT;
            s.wheelDx = 2.0 * DT;
            e.predict(s);
        }
        // A perfect frame captured at t = 0.1 (robot then at x = 0.2) must give ~zero innovation
        double innov = e.correct(0.1, 0.2, 0.0, 0.05, false);
        assertEquals(0.0, innov, 1e-6);
        assertEquals(0.4, e.x(), 1e-6);
    }
}
