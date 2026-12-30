package frc.robot.subsystems;
import com.ctre.phoenix6.hardware.TalonFX;

import edu.wpi.first.wpilibj2.command.SubsystemBase;
import frc.robot.sim.motor.MotorSimulationDisplay;
import frc.robot.sim.motor.TalonFXMotorSim;
public class wesleynewintake extends SubsystemBase{
public TalonFX motorarm = new TalonFX(1);

public TalonFXMotorSim motorPhysics = TalonFXMotorSim.builder(motorarm).build();
public MotorSimulationDisplay display = new MotorSimulationDisplay("wesintake");

    public void unfold(int speed){
    System.out.println("speed " + speed);
    motorarm.setVoltage(10);
    }
    public void infold(int speed){
    System.out.println("speed " + speed);
    motorarm.setVoltage(-10);
    }
    @Override
    public void simulationPeriodic(){
             motorPhysics.update(1);
             display.update(motorarm.getPosition().getValueAsDouble(),motorarm.getVelocity().getValueAsDouble());
    }
}  
