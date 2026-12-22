package frc.robot.subsystems.vision;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import edu.wpi.first.apriltag.AprilTag;
import edu.wpi.first.cscore.OpenCvLoader;
import edu.wpi.first.hal.HAL;
import edu.wpi.first.math.geometry.Pose2d;
import edu.wpi.first.math.geometry.Pose3d;
import edu.wpi.first.math.geometry.Rotation2d;
import edu.wpi.first.math.geometry.Translation2d;
import frc.robot.lib.AprilTags;
import java.util.List;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.photonvision.PhotonCamera;
import org.photonvision.PhotonPoseEstimator;
import org.photonvision.common.dataflow.structures.Packet;
import org.photonvision.estimation.TargetModel;
import org.photonvision.simulation.PhotonCameraSim;
import org.photonvision.simulation.SimCameraProperties;
import org.photonvision.simulation.VisionTargetSim;
import org.photonvision.targeting.PhotonPipelineMetadata;
import org.photonvision.targeting.PhotonPipelineResult;

/**
 * End to end, without a robot: PhotonLib's camera simulator makes a noise-free result from a known robot pose, it is
 * packed the way Camera logs it, and PoseSolverComparison must decode it and put every strategy on that pose.
 */
class PoseSolverComparisonTest {
    private static final double TIMESTAMP_SEC = 10.0;

    @BeforeAll
    static void setUp() {
        HAL.initialize(500, 0);
        OpenCvLoader.forceStaticLoad();
    }

    private record Scene(Pose2d robot, PhotonPipelineResult result) {}

    /** A robot pose from which the camera sees two or more tags with a multi-tag answer. */
    private static Scene findScene(VisionConstants.CameraConfig config) {
        var layout = AprilTags.getAprilTagFieldLayout();
        var props = new SimCameraProperties();
        props.setCalibration((int) config.intrinsics().width(), (int) config.intrinsics().height(),
                config.intrinsics().cameraMatrix(), config.intrinsics().distortionMatrix());
        props.setCalibError(0.0, 0.0);
        var sim = new PhotonCameraSim(new PhotonCamera("PoseSolverTestCam"), props, layout);
        List<VisionTargetSim> targets = layout.getTags().stream()
                .map(t -> new VisionTargetSim(t.pose, TargetModel.kAprilTag36h11, t.ID)).toList();
        double cameraYaw = config.transform().getRotation().getZ();
        for (AprilTag tag : layout.getTags()) {
            Pose2d tagPose = tag.pose.toPose2d();
            for (double dist : new double[] { 2.0, 3.0, 4.0 }) {
                for (double side : new double[] { 0.0, -0.75, 0.75 }) {
                    Translation2d spot = tagPose.getTranslation()
                            .plus(new Translation2d(dist, side).rotateBy(tagPose.getRotation()));
                    // Face the tag with the camera, not the robot's front.
                    Rotation2d heading = tagPose.getRotation().plus(Rotation2d.k180deg)
                            .minus(Rotation2d.fromRadians(cameraYaw));
                    Pose2d robot = new Pose2d(spot, heading);
                    Pose3d cameraPose = new Pose3d(robot).transformBy(config.transform());
                    PhotonPipelineResult r = sim.process(0, cameraPose, targets);
                    if (r.targets.size() >= 2 && r.getMultiTagResult().isPresent()) {
                        long t = (long) (TIMESTAMP_SEC * 1e6);
                        return new Scene(robot, new PhotonPipelineResult(
                                new PhotonPipelineMetadata(t, t + 20_000, 1, 0), r.targets, r.getMultiTagResult()));
                    }
                }
            }
        }
        return null;
    }

    private static double xyErr(double[][] rows, Pose2d truth) {
        return Math.hypot(rows[0][0] - truth.getX(), rows[1][0] - truth.getY());
    }

    @Test
    void bothCamerasRecoverTheSameRobotFromTag10Alone() {
        var layout = AprilTags.getAprilTagFieldLayout();
        var tag = layout.getTagPose(10).orElseThrow();
        var target = new VisionTargetSim(tag, TargetModel.kAprilTag36h11, 10);
        var robot = new Pose2d(tag.getX() + 2.0, tag.getY() + 0.4, Rotation2d.k180deg);
        for (var config : VisionConstants.CONFIGS) {
            var lens = config.intrinsics();
            var props = new SimCameraProperties();
            props.setCalibration((int) lens.width(), (int) lens.height(), lens.cameraMatrix(), lens.distortionMatrix());
            props.setCalibError(0, 0);
            try (var camera = new PhotonCamera("Tag10" + config.name());
                    var sim = new PhotonCameraSim(camera, props, layout)) {
                var result = sim.process(0, new Pose3d(robot).transformBy(config.transform()), List.of(target));
                assertEquals(1, result.targets.size(), config.name());
                var estimator = new PhotonPoseEstimator(layout, config.transform());
                var pose = estimator.estimateLowestAmbiguityPose(result).orElseThrow().estimatedPose;
                double error = pose.getTranslation().getDistance(new Pose3d(robot).getTranslation());
                assertTrue(error < 0.05, config.name() + " tag 10 translation error (m): " + error);
                assertEquals(0, pose.toPose2d().getRotation().minus(robot.getRotation()).getDegrees(), 2.0);
            }
        }
    }

    @Test
    void everyStrategyFindsTheRobotFromALoggedPacket() {
        VisionConstants.CameraConfig config = VisionConstants.CONFIGS[0];
        Scene scene = findScene(config);
        assertNotNull(scene, "no spot on the field where the simulated camera sees two tags");

        Packet packet = new Packet(512);
        PhotonPipelineResult.photonStruct.pack(packet, scene.result());
        byte[] bytes = packet.getWrittenDataCopy();

        var comparison = new PoseSolverComparison(config);
        comparison.addHeading(TIMESTAMP_SEC - 0.02, scene.robot().getRotation());
        comparison.addHeading(TIMESTAMP_SEC + 0.02, scene.robot().getRotation());
        var out = comparison.compute(bytes, new int[] { bytes.length });

        assertEquals(1, out.ts().length);
        assertEquals(TIMESTAMP_SEC, out.ts()[0], 1e-6);
        assertTrue(out.tagCounts()[0] >= 2);
        // Noise-free image: every solver should land within a few centimetres of the truth.
        assertTrue(xyErr(out.multi(), scene.robot()) < 0.05, "MultiTag off by " + xyErr(out.multi(), scene.robot()));
        assertTrue(xyErr(out.lowAmb(), scene.robot()) < 0.10, "LowestAmbiguity off by " + xyErr(out.lowAmb(), scene.robot()));
        assertTrue(xyErr(out.trig(), scene.robot()) < 0.10, "TrigSolve off by " + xyErr(out.trig(), scene.robot()));
        assertTrue(xyErr(out.constrained(), scene.robot()) < 0.05,
                "Constrained off by " + xyErr(out.constrained(), scene.robot()));

        // One leave-one-out row per tag, each single-tag answer close to the multi-tag one.
        assertEquals(out.tagCounts()[0], out.loo().size());
        for (double[] row : out.loo()) {
            assertFalse(Double.isNaN(row[3]), "LowestAmbiguity gave no single-tag answer");
            assertTrue(row[5] < 0.10, "TrigSolve single-tag error " + row[5]);
            assertTrue(row[7] < 0.10, "Constrained single-tag error " + row[7]);
        }
    }

    @Test
    void emptyAndTruncatedInputGiveNoRows() {
        var comparison = new PoseSolverComparison(VisionConstants.CONFIGS[0]);
        assertEquals(0, comparison.compute(new byte[0], new int[0]).ts().length);
        assertEquals(0, comparison.compute(new byte[3], new int[] { 10 }).ts().length);
    }
}
