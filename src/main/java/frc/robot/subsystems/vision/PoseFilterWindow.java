package frc.robot.subsystems.vision;

import edu.wpi.first.math.geometry.Pose3d;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.stream.DoubleStream;

/** One atomic NT snapshot per camera. Every robot loop contributes, even between NT polls. */
final class PoseFilterWindow {
    private record Counts(double time, int raw, int accepted, int timestamp, int ambiguity,
                          int boundary, int velocity) {}
    private record Geometry(double time, double z, double roll, double ambiguity) {}
    private final Deque<Counts> counts = new ArrayDeque<>();
    private final Deque<Geometry> geometry = new ArrayDeque<>();
    private double nextPublish;

    void observe(double now, Pose3d pose, double ambiguity, int tags) {
        geometry.addLast(new Geometry(now, pose.getZ(), Math.abs(Math.toDegrees(pose.getRotation().getX())),
                tags == 1 && ambiguity >= 0 ? ambiguity : Double.NaN));
    }

    private static double median(DoubleStream values) {
        double[] sorted = values.filter(Double::isFinite).sorted().toArray();
        int n = sorted.length;
        return n == 0 ? Double.NaN : (sorted[(n - 1) / 2] + sorted[n / 2]) / 2;
    }

    /** Returns null between publishes. Time doubles as a heartbeat when counts are unchanged. */
    double[] finish(double now, int raw, int accepted, int timestamp, int ambiguity, int boundary, int velocity) {
        counts.addLast(new Counts(now, raw, accepted, timestamp, ambiguity, boundary, velocity));
        while (!counts.isEmpty() && counts.peekFirst().time() <= now - 1) counts.removeFirst();
        while (!geometry.isEmpty() && geometry.peekFirst().time() <= now - 1) geometry.removeFirst();
        if (now < nextPublish) return null;
        nextPublish = now + 0.2;

        // Order shared with tools/logbench/server/live_nt.py.
        double[] packet = new double[10];
        packet[0] = now;
        for (Counts c : counts) {
            packet[1] += c.raw();
            packet[2] += c.accepted();
            packet[3] += c.timestamp();
            packet[4] += c.ambiguity();
            packet[5] += c.boundary();
            packet[6] += c.velocity();
        }
        packet[7] = median(geometry.stream().mapToDouble(Geometry::z));
        packet[8] = median(geometry.stream().mapToDouble(Geometry::roll));
        packet[9] = median(geometry.stream().mapToDouble(Geometry::ambiguity));
        return packet;
    }
}
