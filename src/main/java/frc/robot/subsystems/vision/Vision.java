package frc.robot.subsystems.vision;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Deque;
import java.util.List;
import java.util.Optional;

import edu.wpi.first.math.geometry.Pose2d;
import edu.wpi.first.math.geometry.Pose3d;
import edu.wpi.first.math.geometry.Rotation2d;
import edu.wpi.first.math.kinematics.ChassisSpeeds;
import edu.wpi.first.util.struct.Struct;
import edu.wpi.first.util.struct.StructSerializable;
import edu.wpi.first.wpilibj.DriverStation;
import edu.wpi.first.wpilibj.Timer;
import edu.wpi.first.wpilibj2.command.SubsystemBase;
import frc.robot.constants.FeatureSwitches;
import frc.robot.lib.AprilTags;
import frc.robot.lib.GlobalField;
import frc.robot.lib.ProceduralStructGenerator;
import frc.robot.lib.Tracer;
import frc.robot.subsystems.vision.VisionConstants.Filtering;
import frc.robot.subsystems.vision.VisionConstants.Health;
import org.littletonrobotics.junction.Logger;

public class Vision extends SubsystemBase {
    private final VisionIO[] ios;
    private final VisionIOInputsAutoLogged[] inputs;

    // Per-camera state for velocity rejection — maintained across loops.
    // Stored here (not in IO) so it is recomputed during replay along with
    // the rest of the filter logic.
    private final Pose2d[] lastAcceptedPose;
    private final double[] lastAcceptedTimestamp;
    // Last PhotonVision sequence id seen per camera (-1 = none yet), for MissedResults.
    private final long[] lastSequenceId;

    // Rolling window of accepted poses per camera, used to compute a pose
    // stability metric — mirrors PhotonVision's dashboard "multi-tag pose
    // standard deviation over the last 100 samples" panel.
    private static final int POSE_STDDEV_WINDOW = 100;
    private final List<Deque<Pose2d>> recentAcceptedPoses;

    // Second window, time-bounded instead of count-bounded — reacts faster to
    // motion transitions than the 100-sample window above and is kept side by
    // side with it so the two can be sanity-checked against each other.
    private static final double POSE_STDDEV_TIME_WINDOW_SEC = 1.0;
    private final List<Deque<TimestampedPose>> recentAcceptedPosesTimed;

    private record TimestampedPose(double timestamp, Pose2d pose) {}

    // Health keeps raw signals in the log, but scores from short time-bounded summaries so one
    // pipeline result cannot make a diagnostic score flap. Geometry gets a shorter window to
    // stay responsive as a camera moves relative to a tag.
    private static final double HEALTH_WINDOW_SEC = 1.0;
    private static final double HEALTH_GEOMETRY_WINDOW_SEC = 0.5;
    private record TimestampedScalar(double timestamp, double value) {}
    private record TimestampedCounts(double timestamp, int accepted, int raw) {}
    private record TimestampedFlag(double timestamp, boolean value) {}
    private final List<Deque<TimestampedScalar>> recentHealthAreas;
    private final List<Deque<TimestampedScalar>> recentHealthAmbiguityFactors;
    private final List<Deque<TimestampedScalar>> recentHealthFps;
    private final List<Deque<TimestampedScalar>> recentHealthLatencies;
    private final List<Deque<TimestampedCounts>> recentHealthAcceptance;
    private final PoseFilterWindow[] filterWindows;
    private final List<Deque<TimestampedFlag>> recentMultiTagFlags;

    private final Timer timerSinceLastSample = new Timer();
    private final ChassisSpeeds speeds = new ChassisSpeeds();
    private final ArrayList<VisionSample> samples = new ArrayList<>();

    // The robot's heading, one sample per loop, logged as an input so replay sees what the robot saw.
    private final VisionHeadingInputsAutoLogged headingInputs = new VisionHeadingInputsAutoLogged();
    private double pendingHeadingTimestampSec = Double.NaN;
    private Rotation2d pendingHeading = Rotation2d.kZero;
    // Replay only (null on the robot): every logged result solved with each PhotonLib strategy.
    private final PoseSolverComparison[] solverComparisons;

    public record VisionUpdate(Pose2d pose, double timestamp, double weightScalar, double avgDistanceMeters)
            implements StructSerializable {
        private static final VisionUpdate kEmpty = new VisionUpdate(Pose2d.kZero, 0.0, 1.0, 0.0);

        public static VisionUpdate empty() { return kEmpty; }

        public static final Struct<VisionUpdate> struct = ProceduralStructGenerator.genRecord(VisionUpdate.class);
    }

    public record VisionSample(Pose2d pose, double timestamp, double weight, double avgDistanceMeters)
            implements StructSerializable {
        public static final Struct<VisionSample> struct = ProceduralStructGenerator.genRecord(VisionSample.class);
    }

    public Vision(VisionIO... ios) {
        this.ios = ios;
        this.inputs = new VisionIOInputsAutoLogged[ios.length];
        this.lastAcceptedPose = new Pose2d[ios.length];
        this.lastAcceptedTimestamp = new double[ios.length];
        this.lastSequenceId = new long[ios.length];
        Arrays.fill(lastSequenceId, -1L);
        this.recentAcceptedPoses = new ArrayList<>(ios.length);
        this.recentAcceptedPosesTimed = new ArrayList<>(ios.length);
        this.recentHealthAreas = new ArrayList<>(ios.length);
        this.recentHealthAmbiguityFactors = new ArrayList<>(ios.length);
        this.recentHealthFps = new ArrayList<>(ios.length);
        this.recentHealthLatencies = new ArrayList<>(ios.length);
        this.recentHealthAcceptance = new ArrayList<>(ios.length);
        filterWindows = new PoseFilterWindow[ios.length];
        Arrays.setAll(filterWindows, i -> new PoseFilterWindow());
        this.recentMultiTagFlags = new ArrayList<>(ios.length);
        this.solverComparisons = new PoseSolverComparison[ios.length];
        if (Logger.hasReplaySource()) {
            for (int i = 0; i < ios.length; i++) {
                for (var config : VisionConstants.CONFIGS) {
                    if (config.name().equals(ios[i].getName())) solverComparisons[i] = new PoseSolverComparison(config);
                }
            }
        }
        for (int i = 0; i < ios.length; i++) {
            inputs[i] = new VisionIOInputsAutoLogged();
            lastAcceptedPose[i] = Pose2d.kZero;
            lastAcceptedTimestamp[i] = 0.0;
            recentAcceptedPoses.add(new ArrayDeque<>(POSE_STDDEV_WINDOW));
            recentAcceptedPosesTimed.add(new ArrayDeque<>());
            recentHealthAreas.add(new ArrayDeque<>());
            recentHealthAmbiguityFactors.add(new ArrayDeque<>());
            recentHealthFps.add(new ArrayDeque<>());
            recentHealthLatencies.add(new ArrayDeque<>());
            recentHealthAcceptance.add(new ArrayDeque<>());
            recentMultiTagFlags.add(new ArrayDeque<>());
        }
    }

    /** The robot's field-relative heading now (FPGA time). Call once per loop, before the scheduler runs. */
    public void setHeading(double timestampSec, Rotation2d heading) {
        pendingHeadingTimestampSec = timestampSec;
        pendingHeading = heading;
    }

    public void updateSpeeds(ChassisSpeeds speeds) {
        this.speeds.vxMetersPerSecond = speeds.vxMetersPerSecond;
        this.speeds.vyMetersPerSecond = speeds.vyMetersPerSecond;
        this.speeds.omegaRadiansPerSecond = speeds.omegaRadiansPerSecond;
    }

    private Optional<VisionSample> gaugeWeight(Pose2d pose, double timestamp,
            double weightScalar, double avgDistMeters) {
        double weight = weightScalar;
        weight *= Filtering.LINEAR_VELOCITY_WEIGHT_COEFFICIENT
                .lerp(Math.hypot(speeds.vxMetersPerSecond, speeds.vyMetersPerSecond));
        // Turn rate by magnitude: the table is keyed 0..12 rad/s, and LerpTable clamps below its first key, so a
        // signed clockwise (negative) rate used to read as 1.0 and never down-weighted vision.
        weight *= Filtering.ANGULAR_VELOCITY_WEIGHT_COEFFICIENT.lerp(Math.abs(speeds.omegaRadiansPerSecond));
        if (DriverStation.isDisabled()) weight = 1.0;
        return Optional.of(new VisionSample(pose, timestamp, weight, avgDistMeters));
    }

    public double timeSinceLastSample() {
        return timerSinceLastSample.get();
    }

    public List<VisionSample> flushSamples() {
        List<VisionSample> out = new ArrayList<>(samples);
        samples.clear();
        return out;
    }

    /**
     * Translation stddev (meters) and circular rotation stddev (degrees) over the given
     * pose window. Rotation uses circular statistics (mean resultant length) so it
     * doesn't break down near the 0/360 wrap boundary. Returns zeros if fewer than 2 samples.
     */
    private static double[] computePoseStdDev(Collection<Pose2d> poses) {
        int n = poses.size();
        if (n < 2) return new double[] {0.0, 0.0, 0.0};

        double sumX = 0.0, sumY = 0.0;
        double sumCos = 0.0, sumSin = 0.0;
        for (Pose2d p : poses) {
            sumX += p.getX();
            sumY += p.getY();
            sumCos += p.getRotation().getCos();
            sumSin += p.getRotation().getSin();
        }
        double meanX = sumX / n;
        double meanY = sumY / n;

        double varX = 0.0, varY = 0.0;
        for (Pose2d p : poses) {
            varX += Math.pow(p.getX() - meanX, 2);
            varY += Math.pow(p.getY() - meanY, 2);
        }
        varX /= n;
        varY /= n;

        double resultantLength = Math.hypot(sumCos, sumSin) / n;
        double thetaStdDevDeg = resultantLength > 0.0
                ? Math.toDegrees(Math.sqrt(-2.0 * Math.log(resultantLength)))
                : 0.0;

        return new double[] {Math.sqrt(varX), Math.sqrt(varY), thetaStdDevDeg};
    }

    private static void trimScalars(Deque<TimestampedScalar> values, double now, double windowSec) {
        while (!values.isEmpty() && values.peekFirst().timestamp() < now - windowSec) {
            values.pollFirst();
        }
    }

    private static void trimCounts(Deque<TimestampedCounts> values, double now) {
        while (!values.isEmpty() && values.peekFirst().timestamp() < now - HEALTH_WINDOW_SEC) {
            values.pollFirst();
        }
    }

    private static void trimFlags(Deque<TimestampedFlag> values, double now) {
        while (!values.isEmpty() && values.peekFirst().timestamp() < now - HEALTH_WINDOW_SEC) {
            values.pollFirst();
        }
    }

    private static double median(Deque<TimestampedScalar> values, double fallback) {
        if (values.isEmpty()) return fallback;
        double[] sorted = values.stream().mapToDouble(TimestampedScalar::value).sorted().toArray();
        int middle = sorted.length / 2;
        return sorted.length % 2 == 0 ? (sorted[middle - 1] + sorted[middle]) / 2.0 : sorted[middle];
    }

    private static double mean(Deque<TimestampedScalar> values, double fallback) {
        return values.isEmpty() ? fallback
                : values.stream().mapToDouble(TimestampedScalar::value).average().orElse(fallback);
    }

    @Override
    public void periodic() {
        long timingStart = frc.robot.util.LoopTimings.begin();
        try {
            periodicImpl();
        } finally {
            frc.robot.util.LoopTimings.end("Timing/Vision", timingStart);
        }
    }

    private void periodicImpl() {
        Tracer.startTrace("VisionPeriodic");

        headingInputs.valid = !Double.isNaN(pendingHeadingTimestampSec);
        headingInputs.timestampSec = headingInputs.valid ? pendingHeadingTimestampSec : 0.0;
        headingInputs.headingRad = pendingHeading.getRadians();
        Logger.processInputs("Vision/Heading", headingInputs);
        if (headingInputs.valid) {
            Rotation2d heading = Rotation2d.fromRadians(headingInputs.headingRad);
            for (int i = 0; i < ios.length; i++) {
                ios[i].addHeadingData(headingInputs.timestampSec, heading);
                if (solverComparisons[i] != null) solverComparisons[i].addHeading(headingInputs.timestampSec, heading);
            }
        }

        for (int i = 0; i < ios.length; i++) {
            String name = ios[i].getName();
            Tracer.startTrace(name + "Periodic");

            long ioStart = frc.robot.util.LoopTimings.begin();
            try {
                ios[i].updateInputs(inputs[i]);
            } catch (Exception e) {
                DriverStation.reportError("Error in VisionIO " + name, e.getStackTrace());
            } finally {
                frc.robot.util.LoopTimings.end("Timing/Vision/" + name + "/ReadInputs", ioStart);
            }
            long logStart = frc.robot.util.LoopTimings.begin();
            Logger.processInputs("Vision/" + name, inputs[i]);
            frc.robot.util.LoopTimings.end("Timing/Vision/" + name + "/ProcessInputs", logStart);

            if (solverComparisons[i] != null && inputs[i].rawResultByteLengths.length > 0) {
                solverComparisons[i].process(inputs[i].rawResultBytes, inputs[i].rawResultByteLengths);
            }

            // -------------------------------------------------------------------
            // All filter logic below runs AFTER processInputs() — this is the
            // replay boundary. Changing any threshold, margin, or LerpTable and
            // running simulateJava against an old .wpilog will show the new
            // filter behaviour against real match data.
            // -------------------------------------------------------------------

            int rejBoundary = 0;
            int rejVelocity = 0;
            int rejAmbiguity = 0;
            int rejTimestamp = 0;
            int tagIdOffset = 0;
            ArrayList<Pose2d> acceptedPoses = new ArrayList<>();
            ArrayList<Double> acceptedTimestamps = new ArrayList<>();
            ArrayList<Pose2d> rejectedBoundaryPoses = new ArrayList<>();
            ArrayList<Pose2d> rejectedVelocityPoses = new ArrayList<>();
            ArrayList<Pose2d> rejectedAmbiguityPoses = new ArrayList<>();
            ArrayList<Pose2d> rejectedTimestampPoses = new ArrayList<>();
            double healthNow = Timer.getFPGATimestamp();

            Deque<TimestampedScalar> healthAreas = recentHealthAreas.get(i);
            Deque<TimestampedScalar> healthAmbiguityFactors = recentHealthAmbiguityFactors.get(i);

            for (int j = 0; j < inputs[i].rawEstimatedPoses.length; j++) {
                Pose3d pose3d = inputs[i].rawEstimatedPoses[j];
                double ts = inputs[i].rawTimestampsSec[j];
                double ambiguity = inputs[i].rawAmbiguities[j];
                int tagCount = inputs[i].rawTagCountsPerResult[j];
                filterWindows[i].observe(healthNow, pose3d, ambiguity, tagCount);
                double sumArea = inputs[i].rawSumTagAreas[j];
                double avgDist = inputs[i].rawAvgDistancesMeters[j];
                double pixelOffset = inputs[i].rawAvgNormalizedPixelOffsets[j];
                double aspectRatio = inputs[i].rawAvgAspectRatioDevs[j];

                // Keep raw geometry in VisionIOInputs for post-match inspection, and retain a
                // short median for the live health score so one noisy solve is not decisive.
                healthAreas.addLast(new TimestampedScalar(healthNow, sumArea));
                healthAmbiguityFactors.addLast(
                        new TimestampedScalar(healthNow, VisionHealth.ambiguityFactor(ambiguity)));

                int[] resultTagIds = Arrays.copyOfRange(
                        inputs[i].rawTagIdsFlat, tagIdOffset, tagIdOffset + tagCount);
                tagIdOffset += tagCount;

                // Future-timestamp rejection — must run before anything uses ts, and before
                // lastAcceptedTimestamp can take a bad value (a future ts there makes dt negative
                // for every later result, so the velocity filter rejects them all).
                if (FeatureSwitches.VISION_FUTURE_TIMESTAMP_REJECTION
                        && ts > healthNow + Filtering.MAX_FUTURE_TIMESTAMP_SEC) {
                    rejTimestamp++;
                    rejectedTimestampPoses.add(pose3d.toPose2d());
                    continue;
                }

                // P3: Ambiguity filter — skip single-tag estimates the PnP solver can't
                // distinguish. Multi-tag results report ambiguity = -1 and always pass.
                if (FeatureSwitches.VISION_AMBIGUITY_THRESHOLD
                        && tagCount == 1 && ambiguity >= Filtering.AMBIGUITY_REJECT_AT) {
                    rejAmbiguity++;
                    rejectedAmbiguityPoses.add(pose3d.toPose2d());
                    continue;
                }

                // P1: Field boundary rejection
                // TODO(2027): Update FIELD_LENGTH and FIELD_WIDTH once 2027 field layout is published.
                if (FeatureSwitches.VISION_FIELD_BOUNDARY_REJECTION) {
                    final double MARGIN = 0.5;
                    final double FIELD_LENGTH = 17.548;
                    final double FIELD_WIDTH = 8.052;
                    final double MAX_Z = 0.75;
                    if (pose3d.getX() < -MARGIN || pose3d.getX() > FIELD_LENGTH + MARGIN
                            || pose3d.getY() < -MARGIN || pose3d.getY() > FIELD_WIDTH + MARGIN
                            || Math.abs(pose3d.getZ()) > MAX_Z) {
                        rejBoundary++;
                        rejectedBoundaryPoses.add(pose3d.toPose2d());
                        continue;
                    }
                }

                Pose2d pose2d = pose3d.toPose2d();

                // Velocity rejection — discard jumps implying motion > 5 m/s between estimates.
                if (lastAcceptedTimestamp[i] > 0.0) {
                    double dt = ts - lastAcceptedTimestamp[i];
                    double dist = pose2d.getTranslation().getDistance(lastAcceptedPose[i].getTranslation());
                    if (dist > dt * 5.0) {
                        rejVelocity++;
                        rejectedVelocityPoses.add(pose2d);
                        continue;
                    }
                }

                // Trust scalar computation
                double trust = ios[i].getTrustScalar();

                // P2: Tag-rankings filter — zero-weight non-scoring tags.
                // TODO(2027): Update TAG_RANKINGS values for 2027 game structure.
                if (FeatureSwitches.VISION_TAG_RANKINGS_FILTER) {
                    for (int tagId : resultTagIds) {
                        trust *= Filtering.TAG_RANKINGS.getOrDefault(tagId, 0.0);
                    }
                }

                trust *= Filtering.AREA_WEIGHT_COEFFICIENT.lerp(sumArea);
                trust *= Filtering.PIXEL_OFFSET_WEIGHT_COEFFICIENT.lerp(pixelOffset);
                trust *= Filtering.HEIGHT_WIDTH_PROPORTION_WEIGHT_COEFFICIENT.lerp(aspectRatio);

                if (DriverStation.isDisabled()) trust = 1.0;

                lastAcceptedPose[i] = pose2d;
                lastAcceptedTimestamp[i] = ts;

                recentMultiTagFlags.get(i).addLast(new TimestampedFlag(healthNow, tagCount >= 2));

                gaugeWeight(pose2d, ts, trust, avgDist).ifPresent(sample -> {
                    timerSinceLastSample.restart();
                    samples.add(sample);
                    acceptedPoses.add(sample.pose());
                    acceptedTimestamps.add(ts);
                    GlobalField.setObject(name + "Camera", sample.pose());
                });
            }

            Logger.recordOutput("Vision/" + name + "/AcceptedPoses",
                    acceptedPoses.toArray(new Pose2d[0]));
            Logger.recordOutput("Vision/" + name + "/RejectedBoundary", rejBoundary);
            Logger.recordOutput("Vision/" + name + "/RejectedVelocity", rejVelocity);
            Logger.recordOutput("Vision/" + name + "/RejectedAmbiguity", rejAmbiguity);
            Logger.recordOutput("Vision/" + name + "/RejectedTimestamp", rejTimestamp);
            Logger.recordOutput("Vision/" + name + "/RejectedTimestampPoses",
                    rejectedTimestampPoses.toArray(new Pose2d[0]));
            Logger.recordOutput("Vision/" + name + "/RejectedBoundaryPoses",
                    rejectedBoundaryPoses.toArray(new Pose2d[0]));
            Logger.recordOutput("Vision/" + name + "/RejectedVelocityPoses",
                    rejectedVelocityPoses.toArray(new Pose2d[0]));
            Logger.recordOutput("Vision/" + name + "/RejectedAmbiguityPoses",
                    rejectedAmbiguityPoses.toArray(new Pose2d[0]));

            // Pose stability — rolling stddev of the last N accepted poses.
            Deque<Pose2d> window = recentAcceptedPoses.get(i);
            for (Pose2d p : acceptedPoses) {
                window.addLast(p);
                if (window.size() > POSE_STDDEV_WINDOW) {
                    window.pollFirst();
                }
            }
            double[] poseStdDev = computePoseStdDev(window);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevXMeters", poseStdDev[0]);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevYMeters", poseStdDev[1]);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevThetaDegrees", poseStdDev[2]);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevSampleCount", window.size());

            // Pose stability — same idea, but bounded by time (last 1s) instead of sample
            // count, so it reacts to motion transitions independent of FPS. Kept alongside
            // the 100-sample window above for sanity-checking against PhotonVision's panel.
            Deque<TimestampedPose> timedWindow = recentAcceptedPosesTimed.get(i);
            for (int k = 0; k < acceptedPoses.size(); k++) {
                timedWindow.addLast(new TimestampedPose(acceptedTimestamps.get(k), acceptedPoses.get(k)));
            }
            if (!timedWindow.isEmpty()) {
                double latestTs = timedWindow.peekLast().timestamp();
                while (timedWindow.peekFirst().timestamp() < latestTs - POSE_STDDEV_TIME_WINDOW_SEC) {
                    timedWindow.pollFirst();
                }
            }
            List<Pose2d> timedPoses = new ArrayList<>(timedWindow.size());
            for (TimestampedPose tp : timedWindow) timedPoses.add(tp.pose());
            double[] poseStdDev1s = computePoseStdDev(timedPoses);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevXMeters1s", poseStdDev1s[0]);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevYMeters1s", poseStdDev1s[1]);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevThetaDegrees1s", poseStdDev1s[2]);
            Logger.recordOutput("Vision/" + name + "/PoseStdDevSampleCount1s", timedWindow.size());

            // Derived metrics — viewable natively in AdvantageScope Line Graph / Statistics
            int rawCount = inputs[i].rawEstimatedPoses.length;
            double[] summary = filterWindows[i].finish(healthNow, rawCount, acceptedPoses.size(),
                    rejTimestamp, rejAmbiguity, rejBoundary, rejVelocity);
            if (summary != null) Logger.recordOutput("Vision/" + name + "/Health/PoseFilters1s", summary);
            Logger.recordOutput("Vision/" + name + "/ResultsPerLoop", (double) rawCount);
            double acceptanceRatePercent = rawCount > 0 ? 100.0 * acceptedPoses.size() / rawCount : 0.0;
            Logger.recordOutput("Vision/" + name + "/AcceptanceRatePercent", acceptanceRatePercent);
            double latencyMs = inputs[i].rawTimestampsSec.length > 0
                    ? (Timer.getFPGATimestamp()
                       - inputs[i].rawTimestampsSec[inputs[i].rawTimestampsSec.length - 1]) * 1000.0
                    : 0.0;
            Logger.recordOutput("Vision/" + name + "/LatencyMsLatest", latencyMs);

            // Coprocessor-side view: PhotonVision's own processing time, and results it published that
            // never reached us (gaps in its sequence id, carried across loops).
            double pipelineLatencyMax = 0.0;
            for (double ms : inputs[i].pipelineLatenciesMs) pipelineLatencyMax = Math.max(pipelineLatencyMax, ms);
            Logger.recordOutput("Vision/" + name + "/PipelineLatencyMsMax", pipelineLatencyMax);
            int missed = 0;
            for (long seq : inputs[i].sequenceIds) {
                if (lastSequenceId[i] >= 0 && seq > lastSequenceId[i] + 1) missed += (int) (seq - lastSequenceId[i] - 1);
                lastSequenceId[i] = seq;
            }
            Logger.recordOutput("Vision/" + name + "/MissedResults", missed);

            // Live camera-health score (calibration tool Tab 5) — see VisionHealth.java. Raw
            // signals above stay available for diagnosis; the score uses time-windowed values.
            Deque<TimestampedScalar> healthFps = recentHealthFps.get(i);
            Deque<TimestampedScalar> healthLatencies = recentHealthLatencies.get(i);
            Deque<TimestampedCounts> healthAcceptance = recentHealthAcceptance.get(i);
            healthFps.addLast(new TimestampedScalar(healthNow, inputs[i].currentFps));
            healthAcceptance.addLast(new TimestampedCounts(healthNow, acceptedPoses.size(), rawCount));
            if (rawCount > 0) healthLatencies.addLast(new TimestampedScalar(healthNow, latencyMs));

            trimScalars(healthAreas, healthNow, HEALTH_GEOMETRY_WINDOW_SEC);
            trimScalars(healthAmbiguityFactors, healthNow, HEALTH_GEOMETRY_WINDOW_SEC);
            trimScalars(healthFps, healthNow, HEALTH_WINDOW_SEC);
            trimScalars(healthLatencies, healthNow, HEALTH_WINDOW_SEC);
            trimCounts(healthAcceptance, healthNow);
            Deque<TimestampedFlag> multiTagWindow = recentMultiTagFlags.get(i);
            trimFlags(multiTagWindow, healthNow);

            int rawResultsInWindow = healthAcceptance.stream().mapToInt(TimestampedCounts::raw).sum();
            int acceptedResultsInWindow = healthAcceptance.stream().mapToInt(TimestampedCounts::accepted).sum();
            double acceptanceRateWindowed = rawResultsInWindow > 0
                    ? 100.0 * acceptedResultsInWindow / rawResultsInWindow : 0.0;
            double multiTagRatio = multiTagWindow.isEmpty() ? 0.0
                    : multiTagWindow.stream().mapToInt(flag -> flag.value() ? 1 : 0)
                            .average().orElse(0.0);
            double areaForScore = median(healthAreas, 0.0);
            double ambiguityFactorForScore = median(healthAmbiguityFactors, 0.0);
            double fpsForScore = mean(healthFps, 0.0);
            double latencyForScore = median(healthLatencies, 0.0);

            Logger.recordOutput("Vision/" + name + "/Health/ScoringAreaPercent", areaForScore);
            Logger.recordOutput("Vision/" + name + "/Health/ScoringAmbiguityFactorPercent",
                    ambiguityFactorForScore * 100.0);
            Logger.recordOutput("Vision/" + name + "/Health/ScoringFps", fpsForScore);
            Logger.recordOutput("Vision/" + name + "/Health/ScoringAcceptanceRatePercent",
                    acceptanceRateWindowed);
            Logger.recordOutput("Vision/" + name + "/Health/ScoringLatencyMs", latencyForScore);
            Logger.recordOutput("Vision/" + name + "/Health/ScoringMultiTagSampleCount",
                    multiTagWindow.size());

            VisionHealth.CameraHealth health = VisionHealth.computeCameraHealthFromFactors(
                    inputs[i].connected, inputs[i].visibleTagIds.length > 0,
                    VisionHealth.stillnessFactor(Math.hypot(speeds.vxMetersPerSecond, speeds.vyMetersPerSecond),
                            speeds.omegaRadiansPerSecond),
                    VisionHealth.areaFactor(areaForScore), ambiguityFactorForScore,
                    VisionHealth.fpsFactor(fpsForScore, Health.TARGET_FPS),
                    VisionHealth.jitterFactor(Math.hypot(poseStdDev1s[0], poseStdDev1s[1]), poseStdDev1s[2]),
                    VisionHealth.acceptanceRateFactor(acceptanceRateWindowed),
                    VisionHealth.latencyFactor(latencyForScore),
                    VisionHealth.multiTagRatioFactor(multiTagRatio));

            Logger.recordOutput("Vision/" + name + "/Health/ScorePercent", health.score());
            Logger.recordOutput("Vision/" + name + "/Health/Reason", health.reason());
            Logger.recordOutput("Vision/" + name + "/Health/StillnessPercent", health.stillnessPct());
            Logger.recordOutput("Vision/" + name + "/Health/AreaPercent", health.areaPct());
            Logger.recordOutput("Vision/" + name + "/Health/AmbiguityPercent", health.ambiguityPct());
            Logger.recordOutput("Vision/" + name + "/Health/FpsPercent", health.fpsPct());
            Logger.recordOutput("Vision/" + name + "/Health/JitterPercent", health.jitterPct());
            Logger.recordOutput("Vision/" + name + "/Health/AcceptanceRateFactorPercent", health.acceptanceRatePct());
            Logger.recordOutput("Vision/" + name + "/Health/LatencyPercent", health.latencyPct());
            Logger.recordOutput("Vision/" + name + "/Health/MultiTagRatioPercent", health.multiTagRatioPct());
            Logger.recordOutput("Vision/" + name + "/Health/MultiTagRatio", multiTagRatio);

            // Log visible tag positions on the field for AdvantageScope odometry view
            for (int tagId : inputs[i].visibleTagIds) {
                AprilTags.getAprilTagFieldLayout().getTagPose(tagId)
                        .map(Pose3d::toPose2d)
                        .ifPresent(p -> GlobalField.setObject("SeenTag_" + tagId, p));
            }

            Tracer.endTrace();
        }

        // Cross-camera agreement — the one health check above that can catch a systematically
        // mis-calibrated camera (wrong mount transform), which can otherwise look perfectly
        // clean on every single-camera self-consistency metric. Only meaningful with exactly the
        // two-camera Left/Right layout this robot has (see VisionConstants.CONFIGS).
        if (ios.length == 2) {
            double now = Timer.getFPGATimestamp();
            VisionHealth.PairAgreement agreement = VisionHealth.computePairAgreement(
                    lastAcceptedPose[0], lastAcceptedTimestamp[0],
                    lastAcceptedPose[1], lastAcceptedTimestamp[1], now);
            Logger.recordOutput("Vision/CrossCameraAgreement/ScorePercent", agreement.score());
            Logger.recordOutput("Vision/CrossCameraAgreement/Reason", agreement.reason());
            Logger.recordOutput("Vision/CrossCameraAgreement/TranslationDeltaMeters",
                    agreement.translationDeltaMeters());
            Logger.recordOutput("Vision/CrossCameraAgreement/RotationDeltaDegrees",
                    agreement.rotationDeltaDegrees());
        }

        Tracer.endTrace();
    }
}
