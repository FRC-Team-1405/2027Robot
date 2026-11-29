package frc.robot.subsystems.vision;

import edu.wpi.first.math.geometry.Pose3d;
import org.littletonrobotics.junction.AutoLog;

public interface VisionIO {
    @AutoLog
    public static class VisionIOInputs {
        // Camera health
        public boolean connected = false;
        public double currentFps = 0.0;
        public int[] visibleTagIds = new int[0];
        public double latestResultTimestampSec = 0.0;

        // One entry per pipeline result received this cycle, including results with no targets.
        // pipelineLatenciesMs: PhotonVision's capture-to-publish time on the coprocessor (its own
        // processing load, without NT transport or robot-loop wait). sequenceIds: PhotonVision's
        // per-frame counter; a jump of more than 1 means results the robot never received.
        public double[] pipelineLatenciesMs = new double[0];
        public long[] sequenceIds = new long[0];

        // Raw pose estimates — one entry per pipeline result this cycle, BEFORE any filtering.
        // Vision.periodic() applies all rejection logic after Logger.processInputs() so that
        // changes to ambiguity threshold, boundary margins, velocity limit, and trust LerpTables
        // are visible in replay without re-running the robot.
        public Pose3d[] rawEstimatedPoses = new Pose3d[0];
        public double[] rawTimestampsSec = new double[0];
        // -1.0 for multi-tag results (no meaningful single ambiguity score)
        public double[] rawAmbiguities = new double[0];
        public double[] rawAvgDistancesMeters = new double[0];
        public double[] rawSumTagAreas = new double[0];
        public double[] rawAvgNormalizedPixelOffsets = new double[0];
        public double[] rawAvgAspectRatioDevs = new double[0];

        // Tag IDs per result — parallel to rawEstimatedPoses.
        // rawTagCountsPerResult[j] gives how many IDs result j used;
        // rawTagIdsFlat is all those IDs concatenated in order.
        public int[] rawTagCountsPerResult = new int[0];
        public int[] rawTagIdsFlat = new int[0];

        // Every pipeline result with targets this cycle, in full, as PhotonLib packet bytes (before tag
        // pruning), concatenated; rawResultByteLengths[k] is the length of result k. Empty unless the
        // VISION_RAW_RESULT_LOGGING experiment switch is on. Decode with
        // PhotonPipelineResult.photonStruct.unpack(new Packet(bytes)). Lets pose solvers be compared in replay.
        public byte[] rawResultBytes = new byte[0];
        public int[] rawResultByteLengths = new int[0];
    }

    /** The robot's field-relative heading, recorded once per loop as an input so replay sees the same heading
     *  the robot had (the drivetrain itself is not replayed). Used by heading-based pose solvers. */
    @AutoLog
    public static class VisionHeadingInputs {
        public boolean valid = false;
        public double timestampSec = 0.0;
        public double headingRad = 0.0;
    }

    /** Human-readable name used as the Logger key suffix. */
    public default String getName() { return "UnknownCamera"; }

    /** Base trust scalar for this camera, applied before LerpTable multipliers. */
    public default double getTrustScalar() { return 1.0; }

    public default void updateInputs(VisionIOInputs inputs) {}

    /** The robot's field-relative heading at an FPGA timestamp, for heading-based pose solvers. Call every loop. */
    public default void addHeadingData(double timestampSec, edu.wpi.first.math.geometry.Rotation2d heading) {}
}
