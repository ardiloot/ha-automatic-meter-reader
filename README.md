# Automatic Meter Reader

Point a camera at your water, gas, or electricity meter, and Home Assistant reads the digits for you.

- **Easy to set up:** tap the first and the last digit on a photo, and save.
- **Private:** your own Home Assistant reads the photos. Nothing is sent to the internet.
- **Careful:** a reading that is unclear or impossible is ignored.

<img src="docs/setup.png" width="600" alt="The two setup steps on a phone. Photo: the meter is turned straight and cropped. Digits: each digit has its own box, and the number is shown below.">

## What you need

- Home Assistant 2026.12 or newer.
- A meter with **digits on wheels**. Dials and digital displays are not supported.
- A **camera** in Home Assistant that shows the digits sharp and well lit. The meter can be a small part of the photo, sideways, or seen at an angle of up to about 30 degrees. The row of digits should be at least 200 pixels wide.

No camera yet? An ESP32-CAM (AI-Thinker) has its own flash, so it also works in the dark. Install [meter-camera.yaml](esphome/meter-camera.yaml) on it with [ESPHome](https://esphome.io), and add it to Home Assistant. Turn the lens slightly counterclockwise to focus on something close, and lower **Flash brightness** if there is glare.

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
4. **Photo:** turn the photo or draw a box around the meter if the digits are hard to see, then tap **Next**. Only choose a lens correction for a wide-angle lens.
5. **Digits:** tap the first digit, then the last digit, or tap **Find automatically**. If the number is the same as on your meter, tap **Save**.

Your meter is now a device with:

| Name | What it is |
| --- | --- |
| **Total** | The number on your meter |
| **Picture** | The last photo, with the digits as they were read |
| **Read now** | A button that reads the meter right away |
| **Confidence** | How clear the digits were (disabled by default) |

One camera can read several meters. Add each meter separately.

## What you can do with it

- **Energy dashboard:** add **Total**, and see your use per hour, day, and month.
- **Bills:** a [utility meter](https://www.home-assistant.io/integrations/utility_meter/) helper counts your use per day, month, or year.
- **Leaks:** this automation tells you when more than 10 liters of water were used at night.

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

## Change the settings

Go to **Settings** > **Devices & services** > **Automatic Meter Reader**.

Select the **gear icon** of a meter to change these options:

| Option | Default | What it does |
| --- | --- | --- |
| **Read every** | 10 minutes | With 0, the meter is only read when you or an automation press **Read now**. |
| **Minimum confidence** | 85 % | Digits that are less clear are ignored. |
| **Maximum use per hour** | 5 m³ of water, 10 m³ of gas, or 50 kWh | Larger jumps are ignored. |
| **Save photos** | Off | Keeps every photo in your media folder, under `automatic_meter_reader`. The photos of a day become one zip file. An ESP32-CAM needs about 2 GB per year, and nothing is deleted automatically. |

Select **Reconfigure** in the `⋮` menu to take a new photo and repeat the setup. Do this when the meter was replaced or the camera moved a lot. Small movements are corrected automatically.

## When it does not work

**The total stays the same.** Either nothing was used, or the last readings were unclear or impossible, so they were ignored. To find out, open **Total** and select **Details** in the `⋮` menu: every good reading updates **Last valid reading**. If you use automatic readings, a notice appears in **Settings** after 24 hours without a good one.

First look at **Picture** on the device page. The blue line shows where the digits were during setup. If the boxes are not on the digits, or you see the whole photo, the camera moved too far: select **Reconfigure**.

The `filter_status` attribute of **Total** gives the exact reason:

| `filter_status` | Reason | What to do |
| --- | --- | --- |
| `rejected_low_confidence` | A digit is unclear. | Clean the glass, improve the light, or lower **Minimum confidence**. |
| `indeterminate_digit` | A wheel is between two digits. | Wait until the wheel moves on. |
| `rejected_alignment` | The meter is not where it was during setup. | Point the camera back, or select **Reconfigure**. |
| `rejected_jump` | The number is higher than **Maximum use per hour** allows. | If the number in **Picture** is right, select **Reconfigure**. If it happens again, raise the limit. |
| `rejected_regression` | The number is lower than the last total. | If the number in **Picture** is right, for example with a new meter, select **Reconfigure**. |

Still stuck? [Open an issue](https://github.com/ardiloot/ha-automatic-meter-reader/issues), and add the meter's diagnostics. They do not contain your photos.

## Good to know

- There is no live flow rate, only a new total at every reading.
- While the last wheel turns, it counts as 0. With three decimals, the total can then be up to 9 liters too low.
- Meters that run backwards, for example because of solar panels, are not supported.
- The wide-angle correction fits the 120° lens of an ESP32-CAM. With another lens, the row of digits can stay slightly bent.

## Remove

Delete the meter in **Settings** > **Devices & services** > **Automatic Meter Reader**, then uninstall the integration. Saved photos stay in the media folder.

## Development

```shell
uv run pytest -n auto
node --test tests/test_panel.mjs
uv run pre-commit run --all-files
```

The digits are read by a small neural network from [meter-digits-recognizer](https://github.com/ardiloot/meter-digits-recognizer).
