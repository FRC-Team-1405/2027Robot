package frc.robot.sim.motor;

import edu.wpi.first.util.sendable.SendableRegistry;
import edu.wpi.first.wpilibj.smartdashboard.Mechanism2d;
import edu.wpi.first.wpilibj.smartdashboard.MechanismLigament2d;
import edu.wpi.first.wpilibj.smartdashboard.SmartDashboard;
import edu.wpi.first.wpilibj.util.Color;
import edu.wpi.first.wpilibj.util.Color8Bit;
import java.util.ArrayList;
import java.util.List;

/** Mechanism-shaft octagon and signed-velocity bar, independent of any motor controller. */
public final class MotorSimulationDisplay implements AutoCloseable {
    private final String name;
    private final Mechanism2d mechanism;
    private boolean closed;
    private final List<MechanismLigament2d> ligaments = new ArrayList<>();
    private final MechanismLigament2d arm;
    private final MechanismLigament2d velocity;

    public MotorSimulationDisplay(String name) {
        this.name = java.util.Objects.requireNonNull(name, "name");
        if (name.isBlank()) throw new IllegalArgumentException("display name must not be blank");
        mechanism = new Mechanism2d(1, 1);
        var color = new Color8Bit(Color.kAliceBlue);
        velocity = mechanism.getRoot("velocity", 0.75, 0.5)
            .append(new MechanismLigament2d("bar", 0, 90, 6, color));
        ligaments.add(velocity);
        var midline = mechanism.getRoot("midline", 0.7, 0.5)
            .append(new MechanismLigament2d("midline", 0.1, 0, 3, new Color8Bit(Color.kCyan)));
        ligaments.add(midline);
        arm = mechanism.getRoot("position", 0.25, 0.5)
            .append(new MechanismLigament2d("arm", 0.2, 0, 0, color));
        ligaments.add(arm);
        var previous = arm;
        for (int i = 1; i <= 8; i++) {
            previous = previous.append(new MechanismLigament2d("side" + i, 0.15307,
                i == 1 ? 112.5 : 45, 6, color));
            ligaments.add(previous);
        }
        SmartDashboard.putData(name, mechanism);
    }

    public void update(double mechanismPositionRotations, double mechanismVelocityRps) {
        if (closed) throw new IllegalStateException("display is closed");
        if (!Double.isFinite(mechanismPositionRotations) || !Double.isFinite(mechanismVelocityRps)) {
            throw new IllegalArgumentException("position and velocity must be finite");
        }
        arm.setAngle(mechanismPositionRotations * 360);
        velocity.setLength(Math.abs(mechanismVelocityRps) / 120);
        velocity.setAngle(mechanismVelocityRps < 0 ? -90 : 90);
        SmartDashboard.putNumber(name + "/PositionRotations", mechanismPositionRotations);
        SmartDashboard.putNumber(name + "/VelocityRps", mechanismVelocityRps);
    }

    @Override public void close() {
        if (closed) return;
        closed = true;
        SendableRegistry.remove(mechanism);
        for (var ligament : ligaments) ligament.close();
        mechanism.close();
    }

    public void update(int i) {
        // TODO Auto-generated method stub
        throw new UnsupportedOperationException("Unimplemented method 'update'");
    }
}
