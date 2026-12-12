package frc.robot.subsystems;
import com.ctre.phoenix6.hardware.TalonFX;
public class wesleynewintake {
public TalonFX moterarm = new TalonFX(1);

    public void unfold(int speed){
    System.out.println("speed " + speed);
    moterarm.setPosition(10);
    }
    public void infold(int speed){
    System.out.println("speed " + speed);
    moterarm.setPosition(0);
    }
}  
