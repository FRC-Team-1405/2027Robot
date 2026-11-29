package frc.robot.subsystems.vision;

import edu.wpi.first.math.Matrix;
import edu.wpi.first.math.geometry.Pose2d;
import edu.wpi.first.math.geometry.Pose3d;
import edu.wpi.first.math.geometry.Rotation2d;
import edu.wpi.first.math.numbers.N1;
import edu.wpi.first.math.numbers.N3;
import edu.wpi.first.math.numbers.N8;
import edu.wpi.first.wpilibj.DriverStation;
import frc.robot.lib.AprilTags;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;
import org.littletonrobotics.junction.Logger;
import org.photonvision.EstimatedRobotPose;
import org.photonvision.PhotonPoseEstimator;
import org.photonvision.common.dataflow.structures.Packet;
import org.photonvision.estimation.TargetModel;
import org.photonvision.targeting.PhotonPipelineResult;
import org.photonvision.targeting.PhotonTrackedTarget;

/**
 * Replay-only: solves every logged PhotonVision result with each PhotonLib pose strategy, side by side, and logs
 * the answers so docs/experiments/vision/pose-solver-comparison/analyze.py can compare them. Never runs on the
 * robot (zero roboRIO cost); it needs logs recorded with the VISION_RAW_RESULT_LOGGING experiment switch on.
 *
 * <p>Per result (outputs under {@code PoseSolvers/<camera>/}): timestamp, tag count, and x / y / heading from
 * <ul>
 *   <li>{@code MultiTag}: PhotonVision's coprocessor multi-tag solve (what the robot uses with 2+ tags),</li>
 *   <li>{@code LowestAmbiguity}: the best single tag (the robot's 2026 fallback),</li>
 *   <li>{@code TrigSolve}: PNP_DISTANCE_TRIG_SOLVE, best tag's distance + angle + gyro heading,</li>
 *   <li>{@code Constrained}: CONSTRAINED_SOLVEPNP over all the result's tags, heading fixed to the gyro,</li>
 * </ul>
 * NaN where a strategy gave no answer.
 *
 * <p>Leave-one-out ({@code PoseSolvers/<camera>/Loo/...}): for every result with a multi-tag answer, each of its
 * tags alone is solved with the single-tag strategies and compared with the multi-tag answer from the same frame.
 * That is an accuracy proxy that needs no ground truth: how far each single-tag solver lands from the all-tags
 * answer, by tag distance.
 *
 * <p>Caveat: the intrinsics are VisionConstants' (calibrated at 800x600). Results taken at another resolution
 * give wrong answers for Constrained (it reprojects corners); the others use PhotonVision's own per-tag solves.
 */
final class PoseSolverComparison {
    private static final double CONSTRAINED_HEADING_SCALE = 1.0;

    private final String name;
    private final PhotonPoseEstimator estimator;
    private final Matrix<N3, N3> cameraMatrix;
    private final Matrix<N8, N1> distCoeffs;
    private boolean constrainedFailed = false;

    PoseSolverComparison(VisionConstants.CameraConfig config) {
        this.name = config.name();
        this.estimator = new PhotonPoseEstimator(AprilTags.getAprilTagFieldLayout(), config.transform());
        this.estimator.setTagModel(TargetModel.kAprilTag36h11);
        this.cameraMatrix = config.intrinsics().cameraMatrix();
        this.distCoeffs = config.intrinsics().distortionMatrix();
    }

    String name() {
        return name;
    }

    void addHeading(double timestampSec, Rotation2d heading) {
        estimator.addHeadingData(timestampSec, heading);
    }

    /** What one loop's results gave; rows of the pose arrays are x, y, heading (rad). */
    record Output(double[] ts, int[] tagCounts, double[] bestTagDistance,
            double[][] multi, double[][] lowAmb, double[][] trig, double[][] constrained, List<double[]> loo) {}

    static final String[] LOO_KEYS = { "TagId", "TagDistanceMeters", "Ambiguity",
            "LowestAmbiguityErrXY", "LowestAmbiguityErrHeading",
            "TrigSolveErrXY", "TrigSolveErrHeading",
            "ConstrainedErrXY", "ConstrainedErrHeading" };

    /** One loop's logged results for this camera: solve and log. */
    void process(byte[] flat, int[] lengths) {
        Output o = compute(flat, lengths);
        String p = "PoseSolvers/" + name + "/";
        Logger.recordOutput(p + "TimestampsSec", o.ts());
        Logger.recordOutput(p + "TagCounts", o.tagCounts());
        Logger.recordOutput(p + "BestTagDistanceMeters", o.bestTagDistance());
        record(p + "MultiTag", o.multi());
        record(p + "LowestAmbiguity", o.lowAmb());
        record(p + "TrigSolve", o.trig());
        record(p + "Constrained", o.constrained());
        for (int c = 0; c < LOO_KEYS.length; c++) {
            double[] col = new double[o.loo().size()];
            for (int j = 0; j < o.loo().size(); j++) col[j] = o.loo().get(j)[c];
            Logger.recordOutput(p + "Loo/" + LOO_KEYS[c], col);
        }
    }

    Output compute(byte[] flat, int[] lengths) {
        List<PhotonPipelineResult> results = decode(flat, lengths);
        int n = results.size();
        double[] ts = new double[n];
        int[] tagCounts = new int[n];
        double[] bestTagDistance = new double[n];
        double[][] multi = nanRows(n), lowAmb = nanRows(n), trig = nanRows(n), constrained = nanRows(n);

        List<double[]> loo = new ArrayList<>(); // tagId, distance, ambiguity, err xy / heading per strategy

        for (int k = 0; k < n; k++) {
            PhotonPipelineResult r = results.get(k);
            ts[k] = r.getTimestampSeconds();
            tagCounts[k] = r.targets.size();
            PhotonTrackedTarget best = r.getBestTarget();
            bestTagDistance[k] = best == null ? Double.NaN : best.getBestCameraToTarget().getTranslation().getNorm();

            Optional<EstimatedRobotPose> m = estimator.estimateCoprocMultiTagPose(r);
            Optional<EstimatedRobotPose> la = estimator.estimateLowestAmbiguityPose(r);
            put(multi, k, m);
            put(lowAmb, k, la);
            put(trig, k, estimator.estimatePnpDistanceTrigSolvePose(r));
            Optional<EstimatedRobotPose> seed = m.isPresent() ? m : la;
            if (seed.isPresent()) {
                put(constrained, k, constrained(r, seed.get().estimatedPose));
            }

            if (m.isEmpty() || r.targets.size() < 2) continue;
            Pose2d ref = m.get().estimatedPose.toPose2d();
            for (PhotonTrackedTarget t : r.targets) {
                PhotonPipelineResult single = new PhotonPipelineResult(r.metadata, List.of(t), Optional.empty());
                Optional<EstimatedRobotPose> sLa = estimator.estimateLowestAmbiguityPose(single);
                Optional<EstimatedRobotPose> sTrig = estimator.estimatePnpDistanceTrigSolvePose(single);
                Optional<EstimatedRobotPose> sCon = sLa.isPresent()
                        ? constrained(single, sLa.get().estimatedPose) : Optional.empty();
                loo.add(new double[] {
                        t.getFiducialId(),
                        t.getBestCameraToTarget().getTranslation().getNorm(),
                        t.getPoseAmbiguity(),
                        xyErr(sLa, ref), headingErr(sLa, ref),
                        xyErr(sTrig, ref), headingErr(sTrig, ref),
                        xyErr(sCon, ref), headingErr(sCon, ref) });
            }
        }

        return new Output(ts, tagCounts, bestTagDistance, multi, lowAmb, trig, constrained, loo);
    }

    private Optional<EstimatedRobotPose> constrained(PhotonPipelineResult r, Pose3d seed) {
        if (constrainedFailed) return Optional.empty();
        try {
            return estimator.estimateConstrainedSolvepnpPose(
                    r, cameraMatrix, distCoeffs, seed, false, CONSTRAINED_HEADING_SCALE);
        } catch (Throwable e) { // missing native library in this simulation: say so once, skip the strategy
            constrainedFailed = true;
            DriverStation.reportWarning("PoseSolverComparison: constrained solvePnP unavailable: " + e, false);
            return Optional.empty();
        }
    }

    private static List<PhotonPipelineResult> decode(byte[] flat, int[] lengths) {
        List<PhotonPipelineResult> out = new ArrayList<>(lengths.length);
        int offset = 0;
        for (int len : lengths) {
            if (len <= 0 || offset + len > flat.length) break;
            byte[] one = Arrays.copyOfRange(flat, offset, offset + len);
            offset += len;
            out.add(PhotonPipelineResult.photonStruct.unpack(new Packet(one)));
        }
        return out;
    }

    private static double[][] nanRows(int n) {
        double[][] a = new double[3][n];
        for (double[] row : a) Arrays.fill(row, Double.NaN);
        return a;
    }

    private static void put(double[][] a, int k, Optional<EstimatedRobotPose> e) {
        if (e.isEmpty()) return;
        Pose2d p = e.get().estimatedPose.toPose2d();
        a[0][k] = p.getX();
        a[1][k] = p.getY();
        a[2][k] = p.getRotation().getRadians();
    }

    private static void record(String key, double[][] a) {
        Logger.recordOutput(key + "/X", a[0]);
        Logger.recordOutput(key + "/Y", a[1]);
        Logger.recordOutput(key + "/HeadingRad", a[2]);
    }

    private static double xyErr(Optional<EstimatedRobotPose> e, Pose2d ref) {
        return e.isEmpty() ? Double.NaN
                : e.get().estimatedPose.toPose2d().getTranslation().getDistance(ref.getTranslation());
    }

    private static double headingErr(Optional<EstimatedRobotPose> e, Pose2d ref) {
        return e.isEmpty() ? Double.NaN
                : Math.abs(e.get().estimatedPose.toPose2d().getRotation().minus(ref.getRotation()).getRadians());
    }
}
