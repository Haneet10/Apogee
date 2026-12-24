/*
 * Fly an OpenRocket design in OpenRocket itself and write the numbers Apogee is
 * compared against: mass, CG, CP, normal-force slope and drag build-up at a range of
 * Mach numbers, and full flights for each launch case.
 *
 * OpenRocket is GPL and is not part of this repository. validation/openrocket_reference.py
 * downloads the 23.09 release jar, compiles this file against it and runs it:
 *
 *     python validation/openrocket_reference.py
 *
 * Usage (what the script runs):
 *     java -Djava.awt.headless=true -cp OpenRocket-23.09.jar:. OpenRocketReference \
 *         design.ork out_dir case,rail_m,tilt_deg,heading_deg,wind_ms,wind_from_deg[,maker/motor] ...
 *
 * The optional last field swaps the motor for that case: OpenRocket's own thrust curve
 * for, say, "AeroTech/M650W" goes into the same mount with the same overhang.
 *
 * Output: out_dir/<design>.json (static analysis, motor, flight summaries) and
 * out_dir/<design>-<case>.csv (flight every 0.1 s).
 */

import com.google.inject.Guice;
import com.google.inject.Injector;

import java.io.File;
import java.io.PrintWriter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

import net.sf.openrocket.aerodynamics.AerodynamicForces;
import net.sf.openrocket.aerodynamics.BarrowmanCalculator;
import net.sf.openrocket.aerodynamics.FlightConditions;
import net.sf.openrocket.database.AsynchronousDatabaseLoader;
import net.sf.openrocket.document.OpenRocketDocument;
import net.sf.openrocket.document.Simulation;
import net.sf.openrocket.file.GeneralRocketLoader;
import net.sf.openrocket.logging.WarningSet;
import net.sf.openrocket.masscalc.MassCalculator;
import net.sf.openrocket.masscalc.RigidBody;
import net.sf.openrocket.motor.Motor;
import net.sf.openrocket.motor.MotorConfiguration;
import net.sf.openrocket.motor.ThrustCurveMotor;
import net.sf.openrocket.plugin.PluginModule;
import net.sf.openrocket.rocketcomponent.FlightConfiguration;
import net.sf.openrocket.rocketcomponent.Rocket;
import net.sf.openrocket.simulation.FlightData;
import net.sf.openrocket.simulation.FlightDataBranch;
import net.sf.openrocket.simulation.FlightDataType;
import net.sf.openrocket.simulation.FlightEvent;
import net.sf.openrocket.simulation.SimulationOptions;
import net.sf.openrocket.startup.Application;
import net.sf.openrocket.startup.GuiModule;

public final class OpenRocketReference {

    /** Mach 0.05 to 2.5 in steps of 0.05: fine enough to interpolate through transonic. */
    private static final int MACH_STEPS = 50;

    private static String num(double x) {
        if (Double.isNaN(x) || Double.isInfinite(x)) {
            return "null";
        }
        return String.format(Locale.ROOT, "%.9g", x);
    }

    private static String str(String s) {
        return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    private static AerodynamicForces forces(
            BarrowmanCalculator calc, FlightConfiguration config, RigidBody launch, double mach, double aoa) {
        FlightConditions fc = new FlightConditions(config);
        fc.setMach(mach);
        fc.setAOA(aoa);
        fc.setPitchCenter(launch.getCM());
        return calc.getAerodynamicForces(config, fc, new WarningSet());
    }

    /** The motor's name, mass data and thrust curve as a JSON object. */
    private static void motorJson(StringBuilder json, Motor motor) {
        json.append("{\"designation\": ").append(str(motor.getDesignation()));
        if (motor instanceof ThrustCurveMotor) {
            ThrustCurveMotor t = (ThrustCurveMotor) motor;
            json.append(", \"common_name\": ").append(str(t.getCommonName()));
            json.append(", \"manufacturer\": ").append(str(t.getManufacturer().getDisplayName()));
            json.append(", \"diameter\": ").append(num(t.getDiameter()));
            json.append(", \"length\": ").append(num(t.getLength()));
            json.append(", \"total_impulse\": ").append(num(t.getTotalImpulseEstimate()));
            json.append(", \"burn_time\": ").append(num(t.getBurnTimeEstimate()));
            json.append(", \"launch_mass\": ").append(num(t.getLaunchMass()));
            json.append(", \"burnout_mass\": ").append(num(t.getBurnoutMass()));
            json.append(", \"time\": [");
            double[] ts = t.getTimePoints();
            double[] fs = t.getThrustPoints();
            for (int i = 0; i < ts.length; i++) {
                json.append(i == 0 ? "" : ", ").append(num(ts[i]));
            }
            json.append("], \"thrust\": [");
            for (int i = 0; i < fs.length; i++) {
                json.append(i == 0 ? "" : ", ").append(num(fs[i]));
            }
            json.append("]");
        }
        json.append("}");
    }

    /**
     * A motor from OpenRocket's database by "Maker/Name", the common name or the
     * full designation (e.g. "Cesaroni/M1670", "Cesaroni/1997K650-21A"):
     * the first thrust curve of the matching motor set, the one OpenRocket offers by default.
     */
    private static Motor findMotor(String spec) {
        String[] mm = spec.split("/");
        String maker = mm[0].toLowerCase(Locale.ROOT);
        for (net.sf.openrocket.database.motor.ThrustCurveMotorSet set
                : Application.getThrustCurveMotorSetDatabase().getMotorSets()) {
            String m = set.getManufacturer().getDisplayName().toLowerCase(Locale.ROOT)
                    + " " + set.getManufacturer().getSimpleName().toLowerCase(Locale.ROOT);
            boolean named = set.getCommonName().equalsIgnoreCase(mm[1])
                    || set.getDesignation().equalsIgnoreCase(mm[1]);
            if (m.contains(maker) && named) {
                return set.getMotors().get(0);
            }
        }
        throw new IllegalArgumentException("OpenRocket has no motor " + spec);
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            System.err.println("usage: OpenRocketReference design.ork out_dir [case,rail,tilt,heading,wind,from ...]");
            System.exit(2);
        }
        GuiModule gui = new GuiModule();
        Injector injector = Guice.createInjector(gui, new PluginModule());
        Application.setInjector(injector);
        gui.startLoader();
        // Wait for the motor and preset databases here; otherwise loading a design
        // before they are ready tries to open a progress dialog, which fails headless.
        for (String field : new String[] {"motorLoader", "presetLoader"}) {
            java.lang.reflect.Field f = GuiModule.class.getDeclaredField(field);
            f.setAccessible(true);
            AsynchronousDatabaseLoader loader = (AsynchronousDatabaseLoader) f.get(gui);
            loader.cancelStartupDelay();
            loader.blockUntilLoaded();
        }

        File design = new File(args[0]);
        File out = new File(args[1]);
        out.mkdirs();
        String stem = design.getName().replaceFirst("\\.ork$", "");

        OpenRocketDocument doc = new GeneralRocketLoader(design).load();
        Rocket rocket = doc.getRocket();
        FlightConfiguration config = rocket.getSelectedConfiguration();

        StringBuilder json = new StringBuilder();
        json.append("{\n  \"design\": ").append(str(design.getName()));
        json.append(",\n  \"openrocket\": \"23.09\"");
        json.append(",\n  \"rocket\": ").append(str(rocket.getName()));
        json.append(",\n  \"length\": ").append(num(config.getLength()));
        json.append(",\n  \"reference_diameter\": ").append(num(config.getReferenceLength()));

        RigidBody launch = MassCalculator.calculateLaunch(config);
        RigidBody burnout = MassCalculator.calculateBurnout(config);
        RigidBody dry = MassCalculator.calculateStructure(config);
        json.append(",\n  \"mass\": {");
        json.append("\"dry\": ").append(num(dry.getMass())).append(", \"dry_cg\": ").append(num(dry.getCM().x));
        json.append(", \"liftoff\": ").append(num(launch.getMass())).append(", \"liftoff_cg\": ").append(num(launch.getCM().x));
        json.append(", \"burnout\": ").append(num(burnout.getMass())).append(", \"burnout_cg\": ").append(num(burnout.getCM().x));
        json.append(", \"liftoff_ixx\": ").append(num(launch.getIxx())).append(", \"liftoff_iyy\": ").append(num(launch.getIyy()));
        json.append("}");

        // Motor of the selected configuration.
        json.append(",\n  \"motor\": ");
        MotorConfiguration mc = null;
        for (MotorConfiguration m : config.getActiveMotors()) {
            mc = m;
        }
        if (mc == null) {
            json.append("null");
        } else {
            motorJson(json, mc.getMotor());
        }

        // Static aerodynamics, power off, about the launch CG: at zero angle of attack
        // across the Mach range, then at 5 degrees (body lift moves the CP).
        BarrowmanCalculator calc = new BarrowmanCalculator();
        json.append(",\n  \"aero\": [");
        for (int i = 1; i <= MACH_STEPS; i++) {
            double mach = 0.05 * i;
            AerodynamicForces f = forces(calc, config, launch, mach, 0.0);
            json.append(i == 1 ? "\n    " : ",\n    ");
            json.append("{\"mach\": ").append(num(mach));
            json.append(", \"cp\": ").append(num(f.getCP().x));
            json.append(", \"cn_alpha\": ").append(num(f.getCNa()));
            json.append(", \"cd\": ").append(num(f.getCD()));
            json.append(", \"cd_friction\": ").append(num(f.getFrictionCD()));
            json.append(", \"cd_pressure\": ").append(num(f.getPressureCD()));
            json.append(", \"cd_base\": ").append(num(f.getBaseCD()));
            json.append("}");
        }
        json.append("\n  ]");
        json.append(",\n  \"aero_at_angle\": [");
        double[] angles = {2.0, 5.0, 10.0};
        for (int i = 0; i < angles.length; i++) {
            AerodynamicForces f = forces(calc, config, launch, 0.12, Math.toRadians(angles[i]));
            json.append(i == 0 ? "\n    " : ",\n    ");
            json.append("{\"mach\": 0.12, \"alpha_deg\": ").append(num(angles[i]));
            json.append(", \"cp\": ").append(num(f.getCP().x));
            json.append(", \"cn\": ").append(num(f.getCN()));
            json.append(", \"cm\": ").append(num(f.getCm()));
            json.append("}");
        }
        json.append("\n  ]");

        // Flights.
        // Flights: the launch cases under "flights", motor swaps under "motor_flights".
        StringBuilder launches = new StringBuilder();
        StringBuilder swaps = new StringBuilder();
        Simulation sim = doc.getSimulations().get(0);
        sim.setFlightConfigurationId(config.getId());
        Motor original = mc == null ? null : mc.getMotor();
        for (int c = 2; c < args.length; c++) {
            String[] p = args[c].split(",");
            String name = p[0];
            if (mc != null) {
                mc.setMotor(p.length > 6 ? findMotor(p[6]) : original);
                rocket.fireComponentChangeEvent(
                        net.sf.openrocket.rocketcomponent.ComponentChangeEvent.MOTOR_CHANGE);
            }
            SimulationOptions o = sim.getOptions();
            o.setLaunchRodLength(Double.parseDouble(p[1]));
            o.setLaunchRodAngle(Math.toRadians(Double.parseDouble(p[2])));
            o.setLaunchRodDirection(Math.toRadians(Double.parseDouble(p[3])));
            o.setLaunchIntoWind(false);
            o.setWindSpeedAverage(Double.parseDouble(p[4]));
            o.setWindTurbulenceIntensity(0.0);
            o.setWindDirection(Math.toRadians(Double.parseDouble(p[5])));
            o.setLaunchAltitude(0.0);
            o.setLaunchLatitude(0.0);
            o.setLaunchLongitude(0.0);
            o.setTimeStep(0.01);
            o.setRandomSeed(1);
            sim.simulate();
            FlightData data = sim.getSimulatedData();
            FlightDataBranch b = data.getBranch(0);

            List<String> events = new ArrayList<>();
            for (FlightEvent e : b.getEvents()) {
                events.add("{\"type\": " + str(e.getType().name()) + ", \"time\": " + num(e.getTime()) + "}");
            }
            FlightDataType[] cols = {
                FlightDataType.TYPE_TIME, FlightDataType.TYPE_ALTITUDE, FlightDataType.TYPE_VELOCITY_TOTAL,
                FlightDataType.TYPE_POSITION_X, FlightDataType.TYPE_POSITION_Y, FlightDataType.TYPE_MACH_NUMBER,
                FlightDataType.TYPE_MASS, FlightDataType.TYPE_CG_LOCATION, FlightDataType.TYPE_CP_LOCATION,
                FlightDataType.TYPE_STABILITY, FlightDataType.TYPE_DRAG_COEFF, FlightDataType.TYPE_AOA,
                FlightDataType.TYPE_THRUST_FORCE, FlightDataType.TYPE_ORIENTATION_THETA,
            };
            String[] heads = {"time", "altitude", "speed", "east", "north", "mach", "mass", "cg", "cp",
                "stability", "cd", "aoa", "thrust", "theta"};
            // Motor-swap cases only keep the ascent, which is what they are compared on.
            File csv = new File(out, stem + "-" + name.replaceAll("[^A-Za-z0-9]+", "-") + ".csv");
            double nextT = 0.0;
            double last = b.getLast(FlightDataType.TYPE_TIME);
            double end = p.length > 6 ? data.getTimeToApogee() + 0.05 : last;
            try (PrintWriter pw = new PrintWriter(csv, "UTF-8")) {
                pw.println(String.join(",", heads));
                List<Double> time = b.get(FlightDataType.TYPE_TIME);
                for (int i = 0; i < time.size(); i++) {
                    double t = time.get(i);
                    if (t > end) {
                        break;
                    }
                    if (t + 1e-9 < nextT && i != time.size() - 1) {
                        continue;
                    }
                    nextT = Math.floor(t * 10 + 1e-6) / 10 + 0.1;
                    StringBuilder row = new StringBuilder();
                    for (int k = 0; k < cols.length; k++) {
                        Double v = b.getByIndex(cols[k], i);
                        row.append(k == 0 ? "" : ",");
                        row.append(v == null || v.isNaN() ? "" : String.format(Locale.ROOT, "%.6g", v));
                    }
                    pw.println(row);
                }
            }

            double eastLast = b.getLast(FlightDataType.TYPE_POSITION_X);
            double northLast = b.getLast(FlightDataType.TYPE_POSITION_Y);
            StringBuilder fj = p.length > 6 ? swaps : launches;
            fj.append(fj.length() == 0 ? "\n    " : ",\n    ").append(str(p.length > 6 ? name.replaceFirst("^motor:", "") : name)).append(": {");
            fj.append("\"rail_length\": ").append(p[1]).append(", \"tilt\": ").append(p[2]);
            fj.append(", \"heading\": ").append(p[3]).append(", \"wind_speed\": ").append(p[4]);
            fj.append(", \"wind_from\": ").append(p[5]);
            if (mc != null && p.length > 6) {
                fj.append(", \"motor\": ");
                motorJson(fj, mc.getMotor());
            }
            if (mc != null) {
                fj.append(", \"liftoff_mass\": ").append(num(MassCalculator.calculateLaunch(config).getMass()));
            }
            fj.append(", \"apogee\": ").append(num(data.getMaxAltitude()));
            fj.append(", \"time_to_apogee\": ").append(num(data.getTimeToApogee()));
            fj.append(", \"max_speed\": ").append(num(data.getMaxVelocity()));
            fj.append(", \"max_mach\": ").append(num(data.getMaxMachNumber()));
            fj.append(", \"max_acceleration\": ").append(num(data.getMaxAcceleration()));
            fj.append(", \"rail_exit_speed\": ").append(num(data.getLaunchRodVelocity()));
            fj.append(", \"landing_time\": ").append(num(last));
            fj.append(", \"landing_speed\": ").append(num(data.getGroundHitVelocity()));
            fj.append(", \"landing_east\": ").append(num(eastLast));
            fj.append(", \"landing_north\": ").append(num(northLast));
            fj.append(", \"warnings\": [");
            int k = 0;
            for (Object w : data.getWarningSet()) {
                fj.append(k++ == 0 ? "" : ", ").append(str(w.toString()));
            }
            fj.append("], \"events\": [").append(String.join(", ", events)).append("]}");
        }
        json.append(",\n  \"flights\": {").append(launches).append("\n  }");
        json.append(",\n  \"motor_flights\": {").append(swaps).append("\n  }");
        json.append("\n}\n");
        try (PrintWriter pw = new PrintWriter(new File(out, stem + ".json"), "UTF-8")) {
            pw.print(json);
        }
        System.out.println("wrote " + new File(out, stem + ".json"));
        System.exit(0);
    }
}
