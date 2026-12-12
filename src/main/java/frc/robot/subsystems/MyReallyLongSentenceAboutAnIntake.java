package frc.robot.subsystems;

import com.ctre.phoenix6.hardware.TalonFX;

import edu.wpi.first.wpilibj.smartdashboard.SmartDashboard;
import edu.wpi.first.wpilibj2.command.Command;
import edu.wpi.first.wpilibj2.command.Commands;

public class MyReallyLongSentenceAboutAnIntake {
    // defining and assigning in one line
    public TalonFX armMotor = new TalonFX(1);

    // public return type name
    public Command unfold(int speed) {
        return Commands.runOnce(
                () -> {
                    System.out.println("UNFOLD!!! At " + speed + " speed.");
                    armMotor.setPosition(10);
                });
        
    }

    public void SimulationPeriodic(Command unfold){
        //TODO: Trying to update and display values in sim
        
        SmartDashboard.putData("IntakePosition", unfold);

    }
}
// IT IS FINISHED!!!