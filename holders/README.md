# Camera holders

Print one of these to hold an ESP32-CAM in front of your meter. The yellow light shows how the camera looks at the digits.

- **Use a 120° lens.** The camera is only 4 to 7 cm away from the digits, and the usual lens is too narrow for that. You can replace the camera of an ESP32-CAM: look for an OV2640 with a 120° lens and a short cable (21 mm).
- During setup, choose **Wide-angle (120°)** as **Lens correction**.
- Slide the board into the clip so that its flash stays free.
- The files already lie flat. PLA with 0.2 mm layers works well.

## Ring

<img src="ring.png" width="400" alt="A ring clamps around a water meter. A clip on its arm holds the camera above the digits.">

For a round water meter of about **62 mm**. Move the clip up or down on the arm until all digits are in the photo.

Print [ring.stl](ring.stl) and [ring-clip.stl](ring-clip.stl).

## Ring with a mirror

<img src="ring-mirror.png" width="400" alt="A ring on a water meter. The camera stands beside the digits, and looks at them through a mirror at an angle of 45 degrees.">

For a round water meter of about **64 mm** with little space above it, because this holder is only 4 cm high. Glue a mirror of 60 × 26 mm under the slope.

Print [ring-mirror.stl](ring-mirror.stl) with supports.

## Frame with a mirror

<img src="frame-mirror.png" width="400" alt="A frame around the counter of a gas meter. The camera stands on one side, and looks at the digits through a mirror on the other side.">

For a gas meter with a raised counter of about **96 × 60 mm**. Glue a mirror of 96 × 32 mm under the slope.

Print [frame-mirror.stl](frame-mirror.stl).

## With a mirror

A mirror also mirrors the photo, and then the digits cannot be read. Set `horizontal_mirror: false` in [meter-camera.yaml](../esphome/meter-camera.yaml) to correct that.
