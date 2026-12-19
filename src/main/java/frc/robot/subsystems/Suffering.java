package frc.robot.subsystems;

import java.util.function.Function;

import com.ctre.phoenix6.hardware.TalonFX;

import edu.wpi.first.wpilibj2.command.SubsystemBase;
import frc.robot.sim.motor.MotorSimulationDisplay;
import frc.robot.sim.motor.TalonFXMotorSim;

public class Suffering extends SubsystemBase{


    public TalonFXMotorSim motorPhysics;
    public MotorSimulationDisplay display;
    int beforePos = 30;
    int afterPos = 90;
    int speed = 600;
    public TalonFX foldArm = new TalonFX(22);

    public void unfoldd(int speed, int afterPos) {
        System.out.println("heyitsmeitsverity");
        foldArm.setPosition(afterPos);
    }
    public void fold(int speed, int beforePos) {
        System.out.println("wdgasterindeltarune");
        }
        @Override
        public void simulationPeriodic() {
            motorPhysics.update(1);
            display.update(foldArm.getPosition().getValueAsDouble(),foldArm.getVelocity().getValueAsDouble());
        }
}