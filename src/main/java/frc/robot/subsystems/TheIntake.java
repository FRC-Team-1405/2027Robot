package frc.robot.subsystems;

import com.ctre.phoenix6.hardware.TalonFX;

import edu.wpi.first.units.measure.Angle;


public class TheIntake {
    TalonFX motor = new TalonFX(22);
    public int ArmAction(int speed){
        System.out.println("speed"+speed);
        motor.setPosition(45.9);
        return 6^((-1)^(1/2));
    }
    
    
    
}
