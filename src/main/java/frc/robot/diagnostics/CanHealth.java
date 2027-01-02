package frc.robot.diagnostics;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.function.Function;
import java.util.function.Supplier;
import java.util.stream.Collectors;

import com.ctre.phoenix6.BaseStatusSignal;
import com.ctre.phoenix6.CANBus;
import com.ctre.phoenix6.StatusSignal;
import com.ctre.phoenix6.Utils;
import com.ctre.phoenix6.hardware.CANcoder;
import com.ctre.phoenix6.hardware.Pigeon2;
import com.ctre.phoenix6.hardware.TalonFX;
import com.ctre.phoenix6.signals.DeviceEnableValue;

import edu.wpi.first.wpilibj.DriverStation;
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
 * field, all in the same device order. It also reads the fault codes each device already sends, twice a
 * second. LogBench explains them (tools/logbench/server/can_codes.py).
 *
 * <p>Grew out of CanDropoutDiagnostics in the RobotCanDebug repo (October 2026).
 */
public final class CanHealth {
    private static final double SAMPLE_SEC = 0.02;
    private static final double LOG_SEC = 0.2;
    /** Devices send their fault codes 4 times a second, so reading them faster gains nothing. */
    private static final int SAMPLES_PER_CODE_READ = 25;
    /** Older than this and the codes are unknown: BusLoad can turn these frames off on some motors. */
    private static final double CODES_STALE_SEC = 2.0;

    private final Map<String, Bus> buses = new LinkedHashMap<>();
    private final Map<String, Watch> watches = new LinkedHashMap<>();
    private final PeriodicGate logGate = new PeriodicGate();
    private Notifier sampler;
    private CanTraffic traffic;

    /** What the sampler reads from one device. */
    private record Probe(StatusSignal<?> heartbeat, BooleanSupplier resetOccurred, Codes codes) {}

    /** One fault: whether it is on now, and whether it has been on since the faults were last cleared. */
    private record Fault(String name, StatusSignal<Boolean> now, StatusSignal<Boolean> sticky) {}

    /** The codes one device reports. enable is null for sensors, magnet is null for all but CANcoders. */
    private record Codes(List<Fault> faults, StatusSignal<DeviceEnableValue> enable, StatusSignal<?> magnet) {
        void refresh() {
            List<BaseStatusSignal> all = new ArrayList<>();
            for (Fault f : faults) {
                all.add(f.now());
                all.add(f.sticky());
            }
            if (enable != null) all.add(enable);
            if (magnet != null) all.add(magnet);
            BaseStatusSignal.refreshAll(false, all);
        }

        boolean known() {
            return fresh(faults.get(0).now());
        }

        String active() {
            return known() ? names(Fault::now) : "";
        }

        String earlier() {
            return fresh(faults.get(0).sticky()) ? names(Fault::sticky) : "";
        }

        private String names(Function<Fault, StatusSignal<Boolean>> which) {
            return faults.stream().filter(f -> which.apply(f).getValue()).map(Fault::name)
                    .collect(Collectors.joining(","));
        }

        /** The value as text, or "" if the device hasn't sent it lately. */
        static String text(StatusSignal<?> signal) {
            return signal != null && fresh(signal) ? signal.getValue().toString() : "";
        }

        private static boolean fresh(StatusSignal<?> signal) {
            double t = signal.getTimestamp().getTime();
            return t > 0 && Utils.getCurrentTimeSeconds() - t < CODES_STALE_SEC;
        }
    }

    private record Device(int id, String name, String kind, Supplier<Probe> connect) {}

    /** Everything the page needs about one bus at one moment. Handed from the sampling thread to the loop. */
    private record Snapshot(boolean[] connected, boolean[] everSeen, int[] dropouts, int[] reboots,
            double[] ageSec, double[] maxGapMs, boolean statusOk, double utilizationPct, int rec, int tec,
            int txFull, int busOff, CodeText codes) {}

    /** What every device on a bus reports about itself, as text. Read less often than the rest. */
    private record CodeText(boolean[] known, String[] active, String[] earlier, String[] enable, String[] magnet) {}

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
        private CodeText codes;
        private int samples;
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
            if (samples++ % SAMPLES_PER_CODE_READ == 0) codes = readCodes();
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
                    s.BusUtilization * 100, s.REC, s.TEC, s.TxFullCount, s.BusOffCount, codes);
        }

        private CodeText readCodes() {
            int n = probes.length;
            var out = new CodeText(new boolean[n], new String[n], new String[n], new String[n], new String[n]);
            for (int i = 0; i < n; i++) {
                Codes c = probes[i].codes();
                c.refresh();
                out.known()[i] = c.known();
                out.active()[i] = c.active();
                out.earlier()[i] = c.earlier();
                out.enable()[i] = Codes.text(c.enable());
                out.magnet()[i] = Codes.text(c.magnet());
            }
            return out;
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
            return new Probe(d.getVelocity(false), d.getResetOccurredChecker(), new Codes(List.of(
                    new Fault("Hardware", d.getFault_Hardware(false), d.getStickyFault_Hardware(false)),
                    new Fault("Undervoltage", d.getFault_Undervoltage(false), d.getStickyFault_Undervoltage(false)),
                    new Fault("BridgeBrownout", d.getFault_BridgeBrownout(false), d.getStickyFault_BridgeBrownout(false)),
                    new Fault("UnstableSupplyV", d.getFault_UnstableSupplyV(false), d.getStickyFault_UnstableSupplyV(false)),
                    new Fault("OverSupplyV", d.getFault_OverSupplyV(false), d.getStickyFault_OverSupplyV(false)),
                    new Fault("BootDuringEnable", d.getFault_BootDuringEnable(false), d.getStickyFault_BootDuringEnable(false)),
                    new Fault("DeviceTemp", d.getFault_DeviceTemp(false), d.getStickyFault_DeviceTemp(false)),
                    new Fault("ProcTemp", d.getFault_ProcTemp(false), d.getStickyFault_ProcTemp(false)),
                    new Fault("RemoteSensorDataInvalid", d.getFault_RemoteSensorDataInvalid(false), d.getStickyFault_RemoteSensorDataInvalid(false)),
                    new Fault("RemoteSensorReset", d.getFault_RemoteSensorReset(false), d.getStickyFault_RemoteSensorReset(false)),
                    new Fault("FusedSensorOutOfSync", d.getFault_FusedSensorOutOfSync(false), d.getStickyFault_FusedSensorOutOfSync(false)),
                    new Fault("MissingHardLimitRemote", d.getFault_MissingHardLimitRemote(false), d.getStickyFault_MissingHardLimitRemote(false)),
                    new Fault("MissingSoftLimitRemote", d.getFault_MissingSoftLimitRemote(false), d.getStickyFault_MissingSoftLimitRemote(false)),
                    new Fault("MissingDifferentialFX", d.getFault_MissingDifferentialFX(false), d.getStickyFault_MissingDifferentialFX(false)),
                    new Fault("RotorFault1", d.getFault_RotorFault1(false), d.getStickyFault_RotorFault1(false)),
                    new Fault("RotorFault2", d.getFault_RotorFault2(false), d.getStickyFault_RotorFault2(false)),
                    new Fault("ForwardHardLimit", d.getFault_ForwardHardLimit(false), d.getStickyFault_ForwardHardLimit(false)),
                    new Fault("ReverseHardLimit", d.getFault_ReverseHardLimit(false), d.getStickyFault_ReverseHardLimit(false)),
                    new Fault("ForwardSoftLimit", d.getFault_ForwardSoftLimit(false), d.getStickyFault_ForwardSoftLimit(false)),
                    new Fault("ReverseSoftLimit", d.getFault_ReverseSoftLimit(false), d.getStickyFault_ReverseSoftLimit(false)),
                    new Fault("UnlicensedFeatureInUse", d.getFault_UnlicensedFeatureInUse(false), d.getStickyFault_UnlicensedFeatureInUse(false)),
                    new Fault("UsingFusedCANcoderWhileUnlicensed", d.getFault_UsingFusedCANcoderWhileUnlicensed(false), d.getStickyFault_UsingFusedCANcoderWhileUnlicensed(false))),
                    d.getDeviceEnable(false), null));
        }));
        return this;
    }

    public CanHealth cancoder(CANBus can, int id, String name) {
        bus(can).devices.add(new Device(id, name, "CANcoder", () -> {
            CANcoder d = new CANcoder(id, can);
            return new Probe(d.getAbsolutePosition(false), d.getResetOccurredChecker(), new Codes(List.of(
                    new Fault("Hardware", d.getFault_Hardware(false), d.getStickyFault_Hardware(false)),
                    new Fault("Undervoltage", d.getFault_Undervoltage(false), d.getStickyFault_Undervoltage(false)),
                    new Fault("BootDuringEnable", d.getFault_BootDuringEnable(false), d.getStickyFault_BootDuringEnable(false)),
                    new Fault("BadMagnet", d.getFault_BadMagnet(false), d.getStickyFault_BadMagnet(false)),
                    new Fault("UnlicensedFeatureInUse", d.getFault_UnlicensedFeatureInUse(false), d.getStickyFault_UnlicensedFeatureInUse(false))),
                    null, d.getMagnetHealth(false)));
        }));
        return this;
    }

    public CanHealth pigeon(CANBus can, int id, String name) {
        bus(can).devices.add(new Device(id, name, "Pigeon2", () -> {
            Pigeon2 d = new Pigeon2(id, can);
            return new Probe(d.getYaw(false), d.getResetOccurredChecker(), new Codes(List.of(
                    new Fault("Hardware", d.getFault_Hardware(false), d.getStickyFault_Hardware(false)),
                    new Fault("Undervoltage", d.getFault_Undervoltage(false), d.getStickyFault_Undervoltage(false)),
                    new Fault("BootDuringEnable", d.getFault_BootDuringEnable(false), d.getStickyFault_BootDuringEnable(false)),
                    new Fault("BootIntoMotion", d.getFault_BootIntoMotion(false), d.getStickyFault_BootIntoMotion(false)),
                    new Fault("BootupAccelerometer", d.getFault_BootupAccelerometer(false), d.getStickyFault_BootupAccelerometer(false)),
                    new Fault("BootupGyroscope", d.getFault_BootupGyroscope(false), d.getStickyFault_BootupGyroscope(false)),
                    new Fault("UnlicensedFeatureInUse", d.getFault_UnlicensedFeatureInUse(false), d.getStickyFault_UnlicensedFeatureInUse(false))),
                    null, null));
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
                if (traffic != null) traffic.close();
                sampler = null;
            }
            return;
        }
        if (sampler == null) start();
        if (!logGate.ready(Timer.getFPGATimestamp(), LOG_SEC)) return;
        watches.forEach(CanHealth::log);
        if (traffic != null) Logger.recordOutput("CanHealth/rio/Traffic", traffic.latest);
    }

    /** Counts start from zero each time the switch goes on. */
    private void start() {
        watches.clear();
        buses.forEach((key, bus) -> watches.put(key, new Watch(bus)));
        List<Watch> active = List.copyOf(watches.values());
        traffic = watches.containsKey("rio") ? new CanTraffic() : null;
        sampler = new Notifier(() -> {
            active.forEach(Watch::sample);
            if (traffic != null) traffic.sample(Timer.getFPGATimestamp());
        });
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
        Logger.recordOutput(prefix + "CodesKnown", s.codes().known());
        Logger.recordOutput(prefix + "Faults", s.codes().active());
        Logger.recordOutput(prefix + "StickyFaults", s.codes().earlier());
        Logger.recordOutput(prefix + "Enable", s.codes().enable());
        Logger.recordOutput(prefix + "Magnet", s.codes().magnet());
        Logger.recordOutput(prefix + "RobotEnabled", DriverStation.isEnabled());
        // Changes every time, so a page can tell a quiet bus from robot code that stopped logging.
        Logger.recordOutput(prefix + "UpdatedSec", Timer.getFPGATimestamp());
    }
}
