package frc.robot.subsystems;
import com.ctre.phoenix6.hardware.TalonFX;
public class FrazierNewIntake {
public TalonFX motorArm =new TalonFX(1);

public void unfold(int speed){
System.out.println("Speed is: " + speed);
motorArm.set(speed);
}
}