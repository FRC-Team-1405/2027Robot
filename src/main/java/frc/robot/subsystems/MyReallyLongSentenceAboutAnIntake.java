package frc.robot.subsystems;

import com.ctre.phoenix6.hardware.TalonFX;

import edu.wpi.first.wpilibj.smartdashboard.SmartDashboard;
import edu.wpi.first.wpilibj2.command.Command;
import edu.wpi.first.wpilibj2.command.Commands;
import edu.wpi.first.wpilibj2.command.SubsystemBase;

public class MyReallyLongSentenceAboutAnIntake extends SubsystemBase{

    // defining and assigning in one line
    public TalonFX armMotor = new TalonFX(1);
    public TalonFX intakeMotor = new TalonFX(2);

    //ARM CODE
    // public return type name
    public Command unfold(int speed) {
        return Commands.runOnce(
                () -> {
                    System.out.println("UNFOLD!!! At " + speed + " speed.");
                    armMotor.setPosition(10);
                    //putNumber, armMotor had to be converted to a double
                    SmartDashboard.putNumber("MyIntake/ArmMotor/Position", armMotor.getPosition().getValueAsDouble());
                });
        
    }
//TODO: Is this necesary???
    // public Command runUnfold(int speed) {
    //     Command cmd = unfold(603);
    //     SmartDashboard.putData(cmd);
    //     return cmd;
    // }

    public Command fold(int speed) {
        return Commands.runOnce(
            () -> {
                System.out.println("FOLD!!! At " + speed + " speed.");
                armMotor.setPosition(-10);
                SmartDashboard.putNumber("MyIntake/ArmMotor/Position", armMotor.getPosition().getValueAsDouble());
            });
    }


    public Command slurp() {
        return Commands.runOnce(
            () -> {
                System.out.println("SLURP!!!");
                intakeMotor.setVoltage(2);
                SmartDashboard.putNumber("MyIntake/IntakeMotor/Voltage", intakeMotor.getMotorVoltage().getValueAsDouble());
            });
    }
//TODO: See photo, fix this
    @Override
    public void simulationPeriodic() {
        
    }
}
// IT IS FINISHED!!! (The class)