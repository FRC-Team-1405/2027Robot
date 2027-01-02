package frc.robot.subsystems;
import com.ctre.phoenix6.StatusCode;
import com.ctre.phoenix6.configs.MotionMagicConfigs;
import com.ctre.phoenix6.configs.Slot0Configs;
import com.ctre.phoenix6.configs.TalonFXConfiguration;
import com.ctre.phoenix6.hardware.TalonFX;
import com.ctre.phoenix6.controls.MotionMagicVoltage;
import edu.wpi.first.wpilibj2.command.SubsystemBase;
import frc.robot.sim.motor.MotorSimulationDisplay;
import frc.robot.sim.motor.TalonFXMotorSim;



public class wesleynewintake extends SubsystemBase{
    
    public TalonFX motorarm = new TalonFX(1);

    public TalonFXMotorSim motorPhysics = TalonFXMotorSim.builder(motorarm).build();
    public MotorSimulationDisplay display = new MotorSimulationDisplay("wesintake");
    

    TalonFXConfiguration talonFXConfigs = new TalonFXConfiguration();

    MotionMagicVoltage magicVoltage = new MotionMagicVoltage(0);
    MotionMagicConfigs magicMotion = talonFXConfigs.MotionMagic;

    
    public static final String ANSI_RESET = "\u001B[0m";
    public static final String ANSI_RED = "\u001B[31m";
    
    public wesleynewintake() {
        Slot0Configs slot0 = talonFXConfigs.Slot0;
        slot0.kP = 4.8;
    

        StatusCode status = StatusCode.StatusCodeNotInitialized;
        for (int i = 0; i < 5; ++i) {
            status = motorarm.getConfigurator().apply(talonFXConfigs);
            if (status.isOK()) break;
        }
        if (!status.isOK()) {
            System.out.println("Could not configure device. Error: " + status.toString());
        } else {
            System.out.println(ANSI_RED +"Successfully Configured Device " + ANSI_RESET + status.toString());
        }
    } 

    public void unfold(int speed){
    System.out.println("speed " + speed);
    motorarm.setControl(magicVoltage.withPosition(10).withSlot(0));
    }
    public void infold(int speed){
    System.out.println("speed " + speed);
    motorarm.setControl(magicVoltage.withPosition(0).withSlot(0));
    }

    
    @Override
    public void simulationPeriodic(){
             motorPhysics.update(1);
             display.update(motorarm.getPosition().getValueAsDouble(),motorarm.getVelocity().getValueAsDouble());
    }
}  
