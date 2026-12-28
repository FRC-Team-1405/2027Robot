package frc.robot.diagnostics;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.function.Supplier;

import com.ctre.phoenix6.CANBus;
import com.ctre.phoenix6.StatusSignal;
import com.ctre.phoenix6.Utils;
import com.ctre.phoenix6.hardware.CANcoder;
import com.ctre.phoenix6.hardware.Pigeon2;
import com.ctre.phoenix6.hardware.TalonFX;

import edu.wpi.first.wpilibj.Notifier;
import edu.wpi.first.wpilibj.RobotBase;
import edu.wpi.first.wpilibj.Timer;
import frc.robot.constants.ExperimentSwitches;
import frc.robot.util.PeriodicGate;
import org.littletonrobotics.junction.Logger;

/**
 * Which CAN devices are talking right now, for LogBench's CAN Bus page (docs/tools/can-bus-debugger.md).
 * Behind ExperimentSwitches.CAN_HEALTH_LOGGING.
 *
 * <p>Listen-only: it uses its own device objects, so it never touches the signals the subsystems use, never
 * changes a frame rate and never clears a fault. A separate thread reads frame arrival times every
 * {@value #SAMPLE_SEC} s, so a slow robot loop can't look like a CAN dropout. The robot loop only logs the
 * latest snapshot, {@value #LOG_SEC} s apart, as {@code RealOutputs/CanHealth/<bus>/...}: one array per
 * field, all in the same device order.
 *
 * <p>Grew out of CanDropoutDiagnostics in the RobotCanDebug repo (October 2026).
 */
public final class CanHealth {
    private static final double SAMPLE_SEC = 0.02;
    private static final double LOG_SEC = 0.2;

    private final Map<String, Bus> buses = new LinkedHashMap<>();
    private final Map<String, Watch> watches = new LinkedHashMap<>();
    private final PeriodicGate logGate = new PeriodicGate();
    private Notifier sampler;

    /** What the sampler reads from one device. */
    private record Probe(StatusSignal<?> heartbeat, BooleanSupplier resetOccurred) {}

    private record Device(int id, String name, String kind, Supplier<Probe> connect) {}

    /** Everything the page needs about one bus at one moment. Handed from the sampling thread to the loop. */
    private record Snapshot(boolean[] connected, boolean[] everSeen, int[] dropouts, int[] reboots,
            double[] ageSec, double[] maxGapMs, boolean statusOk, double utilizationPct, int rec, int tec,
            int txFull, int busOff) {}

    private static final class Bus {
        final CANBus can;
        final List<Device> devices = new ArrayList<>();

        Bus(CANBus can) {
            this.can = can;
        }
    }

    /** One bus being watched, from the switch going on until it goes off. */
    private static final class Watch {
        final Bus bus;
        final int[] ids;
        final String[] names;
        final String[] kinds;
        private final CanDeviceTracker[] trackers;
        private Probe[] probes;
        volatile Snapshot latest;

        Watch(Bus bus) {
            this.bus = bus;
            ids = bus.devices.stream().mapToInt(Device::id).toArray();
            names = bus.devices.stream().map(Device::name).toArray(String[]::new);
            kinds = bus.devices.stream().map(Device::kind).toArray(String[]::new);
            trackers = bus.devices.stream().map(d -> new CanDeviceTracker()).toArray(CanDeviceTracker[]::new);
        }

        /** Runs on the sampling thread. */
        void sample() {
            // Creating the device objects takes a while, so it happens here rather than in the robot loop.
            if (probes == null) probes = bus.devices.stream().map(d -> d.connect().get()).toArray(Probe[]::new);
            int n = probes.length;
            boolean[] connected = new boolean[n];
            boolean[] everSeen = new boolean[n];
            int[] dropouts = new int[n];
            int[] reboots = new int[n];
            double[] ageSec = new double[n];
            double[] maxGapMs = new double[n];
            for (int i = 0; i < n; i++) {
                CanDeviceTracker t = trackers[i];
                // refresh(false): a missing device is what we are looking for, not a console error.
                StatusSignal<?> heartbeat = probes[i].heartbeat().refresh(false);
                double frame = heartbeat.getTimestamp().getTime();
                boolean heard = frame > 0 && (t.everSeen() || heartbeat.getStatus().isOK());
                double now = Utils.getCurrentTimeSeconds();
                t.update(heard ? frame : Double.NaN, now, probes[i].resetOccurred().getAsBoolean());
                connected[i] = t.connected();
                everSeen[i] = t.everSeen();
                dropouts[i] = t.dropouts();
                reboots[i] = t.reboots();
                ageSec[i] = t.ageSec(now);
                maxGapMs[i] = t.maxGapSec() * 1000;
            }
            var s = bus.can.getStatus();
            latest = new Snapshot(connected, everSeen, dropouts, reboots, ageSec, maxGapMs, s.Status.isOK(),
                    s.BusUtilization * 100, s.REC, s.TEC, s.TxFullCount, s.BusOffCount);
        }
    }

    private Bus bus(CANBus can) {
        String name = can.getName();
        // Both "" and "rio" mean the roboRIO's own bus.
        String key = name.isBlank() || name.equals("rio") ? "rio" : name.replace('/', '_');
        return buses.computeIfAbsent(key, k -> new Bus(can));
    }

    /** Watch a TalonFX. Velocity is the one frame every motor keeps sending (see BusLoad.tuneMechanismMotor). */
    public CanHealth talon(CANBus can, int id, String name) {
        bus(can).devices.add(new Device(id, name, "TalonFX", () -> {
            TalonFX d = new TalonFX(id, can);
            return new Probe(d.getVelocity(false), d.getResetOccurredChecker());
        }));
        return this;
    }

    public CanHealth cancoder(CANBus can, int id, String name) {
        bus(can).devices.add(new Device(id, name, "CANcoder", () -> {
            CANcoder d = new CANcoder(id, can);
            return new Probe(d.getAbsolutePosition(false), d.getResetOccurredChecker());
        }));
        return this;
    }

    public CanHealth pigeon(CANBus can, int id, String name) {
        bus(can).devices.add(new Device(id, name, "Pigeon2", () -> {
            Pigeon2 d = new Pigeon2(id, can);
            return new Probe(d.getYaw(false), d.getResetOccurredChecker());
        }));
        return this;
    }

    /** Call every robot loop. Samples and logs only while the switch is on, on a real robot. */
    public void periodic() {
        if (!RobotBase.isReal() || Logger.hasReplaySource()) return;
        boolean on = ExperimentSwitches.CAN_HEALTH_LOGGING.get();
        if (!on) {
            if (sampler != null) {
                sampler.close();
                sampler = null;
            }
            return;
        }
        if (sampler == null) start();
        if (!logGate.ready(Timer.getFPGATimestamp(), LOG_SEC)) return;
        watches.forEach(CanHealth::log);
    }

    /** Counts start from zero each time the switch goes on. */
    private void start() {
        watches.clear();
        buses.forEach((key, bus) -> watches.put(key, new Watch(bus)));
        List<Watch> active = List.copyOf(watches.values());
        sampler = new Notifier(() -> active.forEach(Watch::sample));
        sampler.setName("CanHealth");
        sampler.startPeriodic(SAMPLE_SEC);
    }

    private static void log(String key, Watch watch) {
        Snapshot s = watch.latest;
        if (s == null) return;
        String prefix = "CanHealth/" + key + "/";
        Logger.recordOutput(prefix + "Ids", watch.ids);
        Logger.recordOutput(prefix + "Names", watch.names);
        Logger.recordOutput(prefix + "Kinds", watch.kinds);
        Logger.recordOutput(prefix + "Connected", s.connected());
        Logger.recordOutput(prefix + "EverSeen", s.everSeen());
        Logger.recordOutput(prefix + "Dropouts", s.dropouts());
        Logger.recordOutput(prefix + "Reboots", s.reboots());
        Logger.recordOutput(prefix + "AgeSec", s.ageSec());
        Logger.recordOutput(prefix + "MaxGapMs", s.maxGapMs());
        Logger.recordOutput(prefix + "StatusOK", s.statusOk());
        Logger.recordOutput(prefix + "UtilizationPct", s.utilizationPct());
        Logger.recordOutput(prefix + "REC", s.rec());
        Logger.recordOutput(prefix + "TEC", s.tec());
        Logger.recordOutput(prefix + "TxFullCount", s.txFull());
        Logger.recordOutput(prefix + "BusOffCount", s.busOff());
        // Changes every time, so a page can tell a quiet bus from robot code that stopped logging.
        Logger.recordOutput(prefix + "UpdatedSec", Timer.getFPGATimestamp());
    }
}
