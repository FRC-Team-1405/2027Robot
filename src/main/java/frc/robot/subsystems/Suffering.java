package frc.robot.subsystems;

import java.util.function.Function;

import com.ctre.phoenix6.hardware.TalonFX;

public class Suffering {
    int beforePos = 30;
    int afterPos = 90;
    int speed = 600;
    public TalonFX foldArm = new TalonFX(22);

    public void unfoldd(int speed, int beforePos, int afterPos) {
        System.out.println("heyitsmeitsverity");
        foldArm.setPosition(90);
    }
    public void fold(int speed, int beforePos, int afterPos) {
        System.out.println("wdgasterindeltarune");
        
    }
}