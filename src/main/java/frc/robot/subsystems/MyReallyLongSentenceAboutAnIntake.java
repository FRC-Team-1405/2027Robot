package frc.robot.subsystems;

import com.ctre.phoenix6.hardware.TalonFX;

public class MyReallyLongSentenceAboutAnIntake {
    //defining and assigning in one line
public TalonFX armMotor = new TalonFX(1);
//public return type name
public void unfold(int speed){
    System.out.println("UNFOLD!!! At " + speed + "speed.");
    armMotor.setPosition(10);
}

}
