# Bundled motor catalogue

Sixteen certified commercial motors, K to M class, in 54, 75 and 98 mm cases.
`apogee motors` lists them and `apogee pick` flies every one that fits a rocket.

* Files copied unchanged from RocketPy (`data/motors/`, commit `d703905`,
  https://github.com/RocketPy-Team/RocketPy, MIT licence). The curves come
  from the manufacturers' certification data as published on thrustcurve.org
  (Cesaroni Technology, AeroTech, Animal Motor Works).
* `Cesaroni_M1670.eng` holds the same thrust data as `examples/motors/`.
* `AeroTech_M1939W.eng` integrates to 10,369 N·s, a little over the M-class
  limit of 10,240 N·s. Apogee keeps the file as published and reports the
  class from the curve, so it shows as class N with a warning.

Add your own motors without touching this folder: put `.eng` files in a
directory and point `APOGEE_MOTOR_PATH` at it (several directories are
separated by `:` on Linux and macOS, `;` on Windows), or pass `--motor-dir`.
