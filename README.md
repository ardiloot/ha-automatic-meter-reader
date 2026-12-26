# Automatic Meter Reader

Point a camera at your water, gas, or electricity meter, and Home Assistant reads the digits for you.

- **Easy to set up:** tap the first and the last digit on a photo, and save.
- **Private:** your own Home Assistant reads the photos. Nothing is sent to the internet.
- **Careful:** a reading that is unclear or impossible is ignored.
- **Forgiving:** when the camera moves a little, it finds the digits again.
- **Finds leaks:** it tells you when water never stops running.

<img src="docs/setup.png" width="700" alt="The two setup steps on a phone. Photo: the meter is turned straight, with a box around its digits. Digits: each digit has its own box, and the number is shown below.">

## What you need

- Home Assistant 2026.12 or newer.
- A meter with **digits on wheels**. Dials and digital displays are not supported.
- A **camera** in Home Assistant that shows the digits sharp, well lit, and not mirrored. The meter can be a small part of the photo, sideways, or seen at an angle of up to about 30 degrees. The row of digits should be at least 200 pixels wide.

No camera yet? An ESP32-CAM (AI-Thinker) also works in the dark, because it turns on its flash for every photo. Install [meter-camera.yaml](esphome/meter-camera.yaml) on it with [ESPHome](https://esphome.io), and add it to Home Assistant. Turn the lens slightly counterclockwise to focus on something close, and lower **Flash brightness** if there is glare.

If you have a 3D printer, you can print one of these [holders](holders/README.md). They keep the camera so close to the meter that it needs a **120° lens**, because the usual one is too narrow.

<a href="holders/README.md"><img src="holders/ring.png" width="32%" alt="A ring around a water meter holds a camera with a 120° lens above the digits."></a> <a href="holders/README.md"><img src="holders/ring-mirror.png" width="32%" alt="A ring on a water meter holds a camera with a 120° lens beside the digits, and a mirror above them."></a> <a href="holders/README.md"><img src="holders/frame-mirror.png" width="32%" alt="A frame on a gas meter holds a camera with a 120° lens on one side, and a mirror on the other."></a>

## Install

[![Open this repository in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ardiloot&repository=ha-automatic-meter-reader&category=integration)

1. Select the button and add the repository. Or go to **Settings** > **Marketplace** > **Add from link**, and enter `https://github.com/ardiloot/ha-automatic-meter-reader`. The first time, the Marketplace asks you to connect GitHub.
2. Select **Install**, and restart Home Assistant.

Upgrading from v1? Remove the old `automatic_meter_reader` entry from `configuration.yaml`, restart Home Assistant, and add your meter again below.

## Add a meter

[![Add the integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=automatic_meter_reader)

1. Select the button. Or go to **Settings** > **Devices & services** > **Add integration** > **Automatic Meter Reader**.
2. Choose the meter, the camera, the unit, and how often to read it.
3. A photo from your camera opens in a new tab. If it does not, select **Open website**. The page is part of your own Home Assistant.
4. **Photo:** turn the photo or draw a box around the digits if they are hard to see, then tap **Next**. Only choose a lens correction for a wide-angle lens.
5. **Digits:** tap the first digit, then the last digit. You can also try **Find automatically**. It works best with a box around the digits, but on many meters it finds nothing. If the number is the same as on your meter, tap **Save**.

Your meter is now a device with:

| Name | What it is |
| --- | --- |
| **Total** | The number on your meter |
| **Leak** | Turns on when water runs without a pause (only for a water meter that is read every 30 minutes or more often, see [Leaks](#leaks)) |
| **Picture** | The last photo and its time, with the digits as they were read |
| **Read now** | A button that reads the meter right away |
| **Confidence** | How clear the digits were (disabled by default) |

One camera can read several meters. Add each meter separately.

## What you can do with it

- **Energy dashboard:** add **Total**, and see your use per hour, day, and month.
- **Bills:** a [utility meter](https://www.home-assistant.io/integrations/utility_meter/) helper counts your use per day, month, or year.
- **Leaks:** a water meter finds most [leaks](#leaks) by itself.
- **Water at night:** this automation tells you when more than 10 liters of water were used at night.

```yaml
alias: Water at night
triggers:
  - trigger: time
    at: "02:00:00"
conditions:
  - "{{ has_value('sensor.water_meter_total') }}"
actions:
  - variables:
      before: "{{ states('sensor.water_meter_total') | float }}"
  - delay: "03:00:00"
  - if: "{{ states('sensor.water_meter_total') | float(before) - before > 0.01 }}"
    then:
      - action: persistent_notification.create
        data:
          title: Water at night
          message: Is there a leak? More than 10 liters were used between 2:00 and 5:00.
```

## Leaks

Every home stops using water now and then, but a leak does not. So **Leak** turns on when one of these is true:

- **Small leak:** no pause of 1 hour for a whole day, or for 2 days if you use more than 300 liters a day.
- **Big leak:** no pause of 20 minutes, until more water ran than you usually use in 3 days, and at least 300 liters.

It turns off after the next pause. This is how long it takes, and how much water is lost until then:

| Leak | Small home, 75 liters a day | Family, 340 liters a day |
| --- | --- | --- |
| Burst pipe, 25 liters a minute | 20 minutes, 500 liters | 50 minutes, 1250 liters |
| Open tap, 10 liters a minute | 40 minutes, 400 liters | 2 hours, 1200 liters |
| Thin stream, 100 liters an hour | 3 hours, 320 liters | 10 hours, 1000 liters |
| Leaking toilet, 400 liters a day | 18 hours, 300 liters | 1½ days, 560 liters |
| Toilet that refills every 15 to 45 minutes | 1 day, 60 to 190 liters | 2 days, 120 to 330 liters |
| Dripping tap, 5 to 50 liters a day | 1 day, 5 to 50 liters | 2 days, 10 to 90 liters |

There is nothing to set up. A drip is noticed long before the number changes, because the photos also show how far the last wheel turned (see [How it works](#how-it-works)). For the last pause of 1 hour, and the liters since the last pause of 20 minutes, open **Leak** and select **Details** in the `⋮` menu.

- **How often to read:** every 30 minutes or more often. Otherwise there is no **Leak**, because short pauses would be missed, and that means false alarms. A photo can be missing now and then, but after an hour without a good reading, **Leak** is unknown and starts again.
- **The first week:** it learns how much you usually use. Until then, a big leak can take as long as a small one.
- **Not found:** a leak that pauses, like a toilet that refills once an hour or less often, and drips of less than 5 liters a day.
- **False alarms:** lawn sprinklers, drip irrigation, and some water softeners can look like a leak. So can a shadow or reflection that keeps moving over the last wheel.
- **Meters that do not show liters:** big leaks take longer, and small ones may not be found. If the last wheel shows whole m³, a burst pipe takes 2 to 3 hours.

## Change the settings

Go to **Settings** > **Devices & services** > **Automatic Meter Reader**.

Select the **gear icon** of a meter to change these options:

| Option | Default | What it does |
| --- | --- | --- |
| **Read every** | 10 minutes | With 0, the meter is only read when you or an automation press **Read now**. With more than 30, there is no **Leak**. |
| **Minimum confidence** | 90 % | A reading is ignored if a digit that changed is less clear than this. |
| **Maximum use per hour** | 5 m³ of water, 10 m³ of gas, or 50 kWh | A reading is ignored if it means that you used more than this. |
| **Save photos** | Off | Keeps every photo in your media folder, under `automatic_meter_reader`. The photos of a day become one zip file. An ESP32-CAM needs about 2 GB per year, and nothing is deleted automatically. |

Select **Reconfigure** in the `⋮` menu to take a new photo and repeat the setup. Do this when the meter was replaced or the camera moved a lot. Small movements are corrected automatically.

## How it works

<img src="docs/how-it-works.png" width="700" alt="Setup photo: a blue line is around the digits that you marked. Step 1, find the digits: the camera moved, and a green box follows every digit. Step 2, read the digits: the row is straight again, and the digit that was read is above every box. Step 3, check the number: 955.629 m³ has clear digits, is not lower than the last total, and is not more than you could have used.">

The setup keeps one photo, and where the digits are in it. After that, Home Assistant takes a new photo every 10 minutes, or as often as you chose. If you chose a lens correction, it comes first. Then every photo goes through three steps:

1. **Find the digits.** The new photo is compared with the setup photo to see how the camera moved, and the boxes move along. Only the area around the digits is compared, because the digits themselves change. Contrast counts instead of brightness, so other light makes little difference. The camera can move by about one digit, turn by 10 degrees, or be 10% closer or farther away.
2. **Read the digits.** The row is cut out and straightened, and a small neural network reads one digit at a time. It looks several times, with the box moved a little. If the digit then changes, it was only a guess, and counts as unclear. The last wheel is often between two digits: it is then shown as `x`, and counts as 0.
3. **Check the number.** The total only changes if all of this is true:
   - The digits that changed are clear. You set the limit with **Minimum confidence**.
   - The number is not lower than the last total.
   - The number is not more than you could have used since then. You set the limit with **Maximum use per hour**.

A wheel can also stop between two digits. That is fine as long as the total can still be the same.

If a step fails, the reading is ignored, and the total stays as it is until the next good one. This is strict on purpose: a missed reading does no harm, because the next good one catches up, but a wrong one would stay in your statistics. So an impossible number is not accepted, no matter how often it comes back. Instead, a repair in **Settings** asks for your help after a day without a good reading.

**Leaks** are found with the same photos, there are no extra ones. After every good reading of a water meter:

1. **Did water run?** The last wheel is compared with how it looked when it last moved. If the two pictures are less than 95% alike, it turned. A tenth of a digit is enough for that. Water also ran if the total went up.
2. **Was there a pause?** If the wheel looked the same for 20 minutes, the liters are counted from there. After 1 hour, the time is also counted from there.
3. **Is it too much?** The liters and the time are compared with the [two limits](#leaks). Your usual use is the average per day of about the last 30 days.

After an hour without a good reading, or when you corrected the total, the liters and the time are counted from the start, because nobody knows what happened in between. A number that is too high for the total still counts here, because it can be a burst pipe.

The limits were tested with 14.5 years of photos of three water meters, without a false alarm, and with [measurements in 31 other homes](https://doi.org/10.4211/hs.0b72cddfc51c45b188e0e6cd8927227e). There, all 6 lasting leaks were found. There were no false alarms in winter, and 13 in 1,200 summer days, mostly from lawn sprinklers.

**During setup**, the same neural network moves the boxes exactly onto the digits after your two taps. **Find automatically** searches the photo for the row instead. It only shows a row in which every digit is clear, so it often finds nothing on a meter that the network does not know. The first total is the number that you confirm with **Save**.

**Everything stays in Home Assistant.** You need no extra app and no graphics card. One reading takes about a quarter of a second on a laptop. The setup photo is saved with the settings of the meter, so it is part of your backups. Other photos are not saved, unless you turn on **Save photos**.

## When it does not work

**A repair appears in Settings.** With automatic readings, this happens after 24 hours without a good one, or later if the meter is read only once or twice a day. Open it to see what is wrong, and to fix it.

**The total is unavailable.** The camera did not send a photo. Check that it is on, and connected to your network. The total comes back with the next photo.

**The total stays the same.** Either nothing was used, or the last readings were ignored. Look at **Picture** on the device page:

- **All good:** green digits are clear. The last one is often yellow, because its wheel is turning.<br>
  <img src="docs/picture-good.jpg" width="400" alt="Green boxes around seven digits, and a yellow box around the last wheel, which is between two digits. The date and time are in the lower left corner.">
- **The time in the corner is old:** the camera repeats its last photo. Restart it.
- **A digit is unclear:** if it changed, the total waits until it is clear again. Often a wheel just stopped between two digits. If it stays red, clean the glass or improve the light.<br>
  <img src="docs/picture-unclear.jpg" width="400" alt="A red box around a wheel that stopped between two digits, and green boxes around the others">
- **The camera moved:** the boxes followed. The blue line shows where the digits were during setup.<br>
  <img src="docs/picture-moved.jpg" width="400" alt="Green boxes on the digits, and a blue line that is a little turned and shifted">
- **The digits were not found:** the camera moved too far, or the photo is dark or blurred. Move the camera back until the blue line is around the digits, or select **Reconfigure**.<br>
  <img src="docs/picture-lost.jpg" width="400" alt="The photo without boxes, and a blue line far above the digits">

For the exact reason, open **Total** and select **Details** in the `⋮` menu. **Last valid reading** shows when the last good reading was, and **Filter status** what happened to the last photo:

| Filter status | Reason | What to do |
| --- | --- | --- |
| `accepted` | The reading was good. | Nothing, the total is right. |
| `rejected_low_confidence` | A digit is unclear. | Clean the glass, improve the light, or lower **Minimum confidence**. |
| `indeterminate_digit` | A wheel is between two digits. | Wait until it moves on. |
| `rejected_photo` | The photo is damaged, or the same as before. | If this continues, restart the camera. |
| `rejected_alignment` | The meter is not where it was during setup. | Point the camera back, or select **Reconfigure**. |
| `rejected_jump` | The number is higher than **Maximum use per hour** allows. | If the number in **Picture** is right, select **Reconfigure**. If it happens again, raise the limit. |
| `rejected_regression` | The number is lower than the last total. | If the number in **Picture** is right, for example with a new meter, select **Reconfigure**. |

Still stuck? [Open an issue](https://github.com/ardiloot/ha-automatic-meter-reader/issues), and add the file that you get with **Download diagnostics** in the `⋮` menu of the meter. It does not contain your photos.

## Good to know

- Not every meter can be read. You see it right away during setup.
- There is no live flow rate, only a new total at every reading.
- While a wheel turns, the total can be slightly too low. The next clear reading catches up.
- Meters that run backwards, for example because of solar panels, are not supported.
- If the total drops by more than 10%, Home Assistant takes it for a new meter that starts at 0, and counts the whole new number as use. If you only corrected the number, for example its decimals, fix this in **Settings** > **Tools** > **Statistics** with **Adjust sum**.
- The wide-angle correction fits the 120° lens of an ESP32-CAM. With another lens, the row of digits can stay slightly bent.

## Remove

Delete the meter in **Settings** > **Devices & services** > **Automatic Meter Reader**, then uninstall the integration. Saved photos stay in the media folder.

## Development

The code in `custom_components/automatic_meter_reader` follows [the three steps](#how-it-works). Everything in `engine` works on plain photos, without Home Assistant.

| File | What it does |
| --- | --- |
| `coordinator.py` | Takes a photo on schedule, and has it read |
| `engine/align.py` | Step 1: finds out how the camera moved |
| `engine/recognizer.py` | Step 2: runs the neural network, with NumPy only |
| `engine/reader.py` | Does steps 1 and 2 for a photo, and draws **Picture** |
| `engine/filter.py` | Step 3: decides whether the number can be right |
| `engine/detect.py` | Setup: searches for the digits, and moves the boxes onto them |
| `sensor.py`, `repairs.py` | **Total**, and the repair when nothing can be read |
| `engine/leak.py`, `binary_sensor.py` | **Leak**: notices water that runs without a pause |
| `config_flow.py`, `panel.py`, `frontend/panel.js` | The setup dialog, and the page where you mark the digits |

The neural network comes from [meter-digits-recognizer](https://github.com/ardiloot/meter-digits-recognizer), where it is trained on photos of real meters.

The tests read photos of eight different meters, listed in `tests/meters.py`.

```shell
uv run pytest -n auto
node --test tests/test_panel.mjs
uv run pre-commit run --all-files
```
