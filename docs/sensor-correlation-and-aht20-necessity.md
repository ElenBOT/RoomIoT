# Sensor correlation and why the separate AHT20 is necessary

Analysis date: 2026-12-23 (Asia/Taipei, UTC+8). All timestamps in this document are **UTC+8**.

Data sources:

- `op0-roomiot`: `data/sensord/history.db`, snapshot taken with `sqlite3 .backup` at 2026-12-23 07:15 and analysed off the board.
- `op0-dht` (DHT11, legacy board): full history from the read-only endpoint `GET /api/export?from=0`.

Every number below was computed from those two data sets. Nothing is estimated.

---

## Executive summary

| Question | Finding |
|---|---|
| Is ENS160 TVOC uncorrelated with temperature and humidity? | **No, not entirely.** Over 9.7 days the rank correlation (Spearman) of TVOC with room humidity (AHT20) is **-0.54**, and with room temperature **+0.19**. The TVOC *baseline* moves with humidity too (Spearman -0.55 against a 3 h rolling median). Short-term changes (first differences) are only weakly linked (\|rho\| <= 0.22). Absolute humidity is only weakly related (Spearman -0.14). So TVOC is not independent of the room climate, but humidity explains only part of it (a linear model on AHT20 temperature + humidity gives R^2 = 0.40). |
| When does the combo module "heat up" (Delta T = AHT21 - AHT20 rises)? | Delta T is **not** higher just because the room is cold (Pearson r = +0.10 with AHT20 temperature; the coldest nights 12-21/12-22 had *low* Delta T around 5.0-5.4 degC). Most sudden rises are caused by the **AHT21 itself getting warmer while the room stayed flat** (e.g. 12-20 18:09-18:31: AHT21 +2.29 degC, AHT20 -0.09 degC). A second, smaller mechanism is **rapid room cooling**: the AHT21 follows slowly, so the gap widens (e.g. 12-20 07:56-08:00: AHT20 fell 1.4 degC in 3 min while AHT21 barely moved). The two highest peaks (9.05 and 9.25 degC) happened on the cold evening of 12-20, but the first long high-Delta T episode (8.22 degC) happened at a room temperature of about 30 degC. |
| Can the AHT21 alone be calibrated to give room temperature/humidity? | **No** (known conclusion, now with more data). Delta T ranges from 4.08 to 9.25 degC (span 5.17 degC). A fixed offset leaves MAE 0.54 degC, P95 1.45 degC, max 2.71 degC. Linear and multi-variable fits fitted on the first half and tested on the second half reach test MAE 0.59-0.60 degC and P95 1.69-1.78 degC. For humidity the best models still leave MAE about 1.5-1.8 %RH and max error 5.6-6.8 %RH. |
| DHT11 (op0-dht) vs AHT20 | Over 13,963 matched samples, DHT11 - AHT20 temperature averages **+0.02 degC** (std 0.37), but the daily mean moved from **-0.48 degC (12-13)** to **+0.59 degC (12-21)**. DHT11 humidity is consistently **about 6.9 %RH low** (mean -6.91, std 0.88). DHT11 steps are 0.1 degC and 1 %RH; AHT20 steps are 0.01. |

**Why the AHT20 is necessary:** it is the only sensor mounted away from the heat sources. The AHT21 sits on the ENS160 + AHT21 combo board next to the ENS160 hotplate and the Orange Pi case, so it measures a local, time-varying offset (4-9 degC) that depends on board activity, airflow and thermal lag, not a constant. The DHT11 tracks the AHT20 much more closely in temperature but its offset drifted by about 1 degC over the ten days and its humidity is biased low by about 7 %RH with 1 %RH steps. Room temperature, humidity, feels-like and AC detection therefore use the AHT20.

---

## Hardware topology

| Sensor | Bus | Placement | Role |
|---|---|---|---|
| **AHT20** | I2C1 (`/dev/i2c-1`, header pins 16/18) | On a 20-30 cm lead away from the board and the ENS160 heater | Room temperature / humidity reference (Temp & Humidity page, `/api/*`, AC detection) |
| **AHT21** | I2C0 | On the ENS160 + AHT21 combo module, attached to the Orange Pi Zero case | Comparison only; also supplies TEMP_IN / RH_IN to the ENS160 |
| **ENS160** | I2C0, 0x52 | Same combo module; the MOX gas sensor has an internal heater | TVOC, eCO2, AQI, validity |
| **BH1750** | I2C0, 0x23 | Combo side | Light (lux) |
| **DHT11** | op0-dht | Separate legacy board in the same room | Comparison only |

The AHT20 and AHT21 share the fixed I2C address 0x38, which is why the AHT20 is on I2C1 (see `drivers/aht20/manifest.json`).
The ENS160 driver writes the AHT21 temperature and humidity into the ENS160 `TEMP_IN` (0x13, Kelvin x 64) and `RH_IN` (0x15, %RH x 512) registers before every read (`data/sensord/build/ens160`, `feed_compensation()`). So the ENS160 compensation uses the **heated** AHT21 values, not the room values from the AHT20.

---

## Dataset coverage and method

Snapshot end: 2026-12-23 07:14:28.

| Series | Rows | First sample | Last sample | Span |
|---|---|---|---|---|
| `aht20.temp` | 13,963 | 2026-12-13 14:17:41 | 2026-12-23 07:14:28 | 232.95 h (9.71 d) |
| `aht20.hum` | 13,963 | 2026-12-13 14:17:41 | 2026-12-23 07:14:28 | 232.95 h (9.71 d) |
| `aht21.temp` | 14,133 | 2026-12-13 11:26:45 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| `aht21.hum` | 14,133 | 2026-12-13 11:26:45 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| `ens160.tvoc` | 14,132 | 2026-12-13 11:26:44 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| `ens160.eco2` | 14,132 | 2026-12-13 11:26:44 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| `ens160.aqi` | 14,132 | 2026-12-13 11:26:44 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| `ens160.validity` | 14,132 | 2026-12-13 11:26:44 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| `bh1750.lux` | 14,131 | 2026-12-13 11:26:45 | 2026-12-23 07:14:28 | 235.80 h (9.82 d) |
| DHT11 (op0-dht), all history | 189,738 | 2026-08-31 15:16:31 | 2026-12-23 07:18:32 | 113.67 d |
| DHT11 inside the AHT20 overlap | 13,794 | 2026-12-13 14:17 | 2026-12-23 07:14 | 232.95 h |

Notes:

- Sampling is once per minute. There is one gap of about 19 min on 2026-12-20 22:16-22:35 (all sensors).
- The AHT21 / ENS160 / BH1750 started about 2 h 51 min before the AHT20 (165 AHT21 samples have no AHT20 partner).
- **Alignment.** Each AHT21 sample was paired with the nearest sample of every other series within +/-30 s. This gives 13,954 paired AHT21/AHT20 samples, from 2026-12-13 14:17:41 to 2026-12-23 07:14:28.
- For change and lag analysis the paired data were averaged into 5-minute bins on the clock grid.
- **Derived quantities.** Absolute humidity AH (g/m^3) = 216.7 x e(T) x RH / 100 / (273.15 + T), with e(T) = 6.112 x exp(17.67 T / (T + 243.5)) hPa. Dew point uses the Magnus formula with 17.62 / 243.12.
- Delta T = AHT21 temp - AHT20 temp. Delta RH = AHT21 hum - AHT20 hum.
- Pearson r measures linear correlation; Spearman rho measures monotonic (rank) correlation and is less sensitive to spikes and to the skew of TVOC.

Ranges in the paired data: AHT20 temperature 21.19-30.50 degC, AHT20 humidity 49.74-75.16 %RH, AHT21 temperature 26.63-38.29 degC, AHT21 humidity 35.65-54.96 %RH, TVOC 0-1307 ppb, lux 0-69.2.

---

## 1. ENS160 + AHT21: is TVOC correlated with temperature and humidity?

### 1.1 ENS160 validity

| validity | Meaning | Rows |
|---|---|---|
| 0 | normal operation | 14,068 |
| 1 | warm-up | 0 |
| 2 | initial start-up | 64 |
| 3 | invalid (driver reports an error, nothing stored) | 0 |

The 64 start-up rows are one run from **2026-12-13 14:01:49 to 15:03:34** (about 62 min), which matches the documented "about 1 h initial start-up after power-up". All correlations below use validity = 0 only. Ten AHT21 timestamps had no ENS160 sample within 30 s.

Valid TVOC: median 141 ppb, mean 222.4, P95 743, max 1307. Daily median TVOC fell from 549 ppb (12-14) to 40 ppb (12-18) and then rose again to 190 ppb (12-21), so there is a slow multi-day drift in the baseline.

eCO2 and AQI are derived from the same MOX signal: Spearman(TVOC, eCO2) = 0.99996, and AQI is a pure threshold of TVOC (1: <= 64 ppb, 2: 65-219, 3: 220-649, 4: >= 650). Their correlations therefore repeat the TVOC result.

### 1.2 Level correlations (1-minute samples, validity = 0)

Pearson r / Spearman rho:

| Variable | TVOC | log1p(TVOC) | eCO2 | AQI |
|---|---|---|---|---|
| AHT20 temp | 0.408 / 0.191 | 0.211 / 0.191 | 0.255 / 0.191 | 0.231 / 0.196 |
| AHT20 hum | -0.381 / -0.542 | -0.500 / -0.542 | -0.512 / -0.542 | -0.453 / -0.487 |
| AHT20 absolute humidity | 0.100 / -0.140 | -0.110 / -0.140 | -0.085 / -0.140 | -0.072 / -0.102 |
| AHT20 dew point | 0.107 / -0.129 | -0.103 / -0.129 | -0.076 / -0.129 | -0.062 / -0.092 |
| AHT21 temp (fed to TEMP_IN) | 0.361 / 0.213 | 0.216 / 0.213 | 0.239 / 0.213 | 0.222 / 0.212 |
| AHT21 hum (fed to RH_IN) | -0.303 / -0.491 | -0.473 / -0.491 | -0.461 / -0.491 | -0.415 / -0.439 |
| AHT21 absolute humidity | 0.105 / -0.130 | -0.091 / -0.130 | -0.071 / -0.130 | -0.058 / -0.095 |
| Delta T | -0.043 / -0.032 | 0.075 / -0.032 | 0.018 / -0.032 | 0.038 / -0.019 |
| Delta RH | 0.403 / 0.450 | 0.374 / 0.450 | 0.430 / 0.450 | 0.369 / 0.410 |
| BH1750 lux | -0.176 / -0.050 | -0.182 / -0.050 | -0.212 / -0.050 | -0.166 / 0.001 |

n = 13,896 for variables that need the AHT20, 14,059 otherwise. The 5-minute and hourly averages give almost the same values (for example 5-minute Spearman TVOC vs AHT20 humidity = -0.543).

Reading the table:

- **Humidity:** moderate negative association, Spearman about -0.54 with the AHT20 and -0.49 with the AHT21. Higher room humidity goes with lower TVOC.
- **Temperature:** weak positive association (Spearman about +0.19). Pearson is higher (0.41) because large TVOC spikes happened on the warmest days.
- **Absolute humidity / dew point:** weak (\|rho\| <= 0.14). The humidity effect is mostly a *relative* humidity effect.
- **Delta T** (module heating): essentially none (\|r\| < 0.08). The self-heating of the module does not show up in TVOC.
- The AHT21 inputs give slightly weaker humidity correlation than the AHT20, which is expected because the AHT21 humidity is distorted by the local heating.

### 1.3 Baseline versus spikes

| Subset | TVOC vs AHT20 hum | log1p(TVOC) vs AHT20 hum | TVOC vs AHT20 temp | log1p(TVOC) vs AHT20 temp | log1p(TVOC) vs AHT20 AH |
|---|---|---|---|---|---|
| All valid (Pearson / Spearman) | -0.381 / -0.542 | -0.500 / -0.542 | 0.408 / 0.191 | 0.211 / 0.191 | -0.110 / -0.140 |
| Baseline only, TVOC <= P95 (743 ppb) | -0.507 / -0.581 | -0.542 / -0.581 | 0.271 / 0.082 | 0.091 / 0.082 | -0.238 / -0.268 |
| 3 h rolling median of TVOC (baseline) | -0.387 / -0.550 | | 0.420 / 0.188 | | 0.106 / -0.144 |
| 3 h rolling 20th percentile of TVOC | -0.422 / -0.577 | | 0.385 / 0.163 | | 0.059 / -0.175 |
| Within-day (daily mean removed, 5-min) | -0.139 / -0.214 | -0.326 / -0.278 | 0.090 / -0.009 | -0.186 / -0.113 | -0.035 / -0.162 |

- Removing the spikes makes the humidity relation **stronger** (Spearman -0.58). The baseline itself drifts with humidity.
- The temperature relation becomes weaker without spikes (Spearman 0.08).
- Within a single day the relation is weaker (Spearman about -0.21 to -0.28). Much of the correlation comes from day-to-day changes, where the TVOC baseline and the room climate both moved over the ten days. Correlation here does not prove that humidity *causes* the TVOC change.

Partial correlations (5-minute means): TVOC vs AHT20 humidity controlling for AHT20 temperature = **-0.530**; log1p(TVOC) vs AHT20 humidity controlling for temperature = **-0.577**; TVOC vs AHT20 temperature controlling for humidity = **+0.546**; TVOC vs AHT20 absolute humidity controlling for temperature = -0.498.

Linear model on 5-minute means: TVOC = 115.6 + 52.10 x AHT20 temp - 19.97 x AHT20 hum, **R^2 = 0.401**. log1p(TVOC) on the same inputs: R^2 = 0.363.

Spikes above P95 by quartile: the highest room-temperature quartile (26.99-30.47 degC) holds 17.3 % of samples above P95, the lowest quartile 0.4 %. By humidity the pattern is not monotonic (15.0 % in the 60.3-66.0 %RH quartile, 0 % in the most humid quartile).

### 1.4 First differences (changes)

5-minute grid, Pearson / Spearman of the change in the ENS160 value against the change in the climate variable over the same window:

| Window | d(TVOC) vs d(AHT20 temp) | d(TVOC) vs d(AHT20 hum) | d(TVOC) vs d(AHT20 AH) | d(log TVOC) vs d(AHT20 temp) | d(log TVOC) vs d(AHT20 hum) |
|---|---|---|---|---|---|
| 5 min | 0.142 / 0.168 | 0.028 / -0.014 | 0.210 / 0.136 | 0.440 / 0.168 | -0.296 / -0.044 |
| 15 min | 0.157 / 0.217 | 0.022 / -0.034 | 0.203 / 0.145 | 0.429 / 0.209 | -0.317 / -0.064 |
| 60 min | 0.209 / 0.221 | -0.080 / -0.116 | 0.133 / 0.108 | 0.302 / 0.180 | -0.242 / -0.151 |

Excluding the largest 1 % of 15-minute log-TVOC changes, the 15-minute d(log TVOC) vs d(AHT20 temp) Pearson drops from 0.429 to 0.308.

The largest simultaneous 15-minute changes are ventilation-like events: the room cools quickly, humidity rises and TVOC drops together. Examples: 12-20 07:57-08:00 (AHT20 -1.7 degC over 15 min, TVOC 53 -> 5 ppb) and 12-20 09:15-09:18 (AHT20 -1.3 degC, TVOC down to 0-9 ppb). So part of the short-term co-movement is fresh air changing both at once, not a sensor artefact.

### 1.5 Lag correlations

Level correlations over lags of -180 to +180 min are flat (for example log1p(TVOC) vs AHT20 humidity Pearson stays between -0.45 and -0.51), because both signals change slowly. For 15-minute differences the correlation peaks at **lag 0** (same time window) and is close to zero at all other lags. No clear lead or lag between climate and TVOC was found at 5-minute resolution.

### 1.6 Interpretation for the MOX sensor and TEMP_IN / RH_IN

- A metal-oxide (MOX) gas sensor measures the resistance of a heated oxide layer. Water vapour and temperature change that resistance, so raw MOX readings depend on humidity and temperature. The ENS160 compensates internally using the values written to TEMP_IN / RH_IN.
- In this installation those registers are fed from the **AHT21**, which reads about 6.4 degC warmer and about 16.8 %RH drier than the room. The compensation therefore sees a different climate from the room air that the MOX element samples.
- The data show a remaining moderate humidity dependence of TVOC (Spearman about -0.54). Whether this is residual sensor humidity dependence, imperfect compensation because of the AHT21 input, or a real co-variation of indoor VOCs with the room climate over these days cannot be separated from this data set alone.
- A useful follow-up experiment: feed TEMP_IN / RH_IN from the AHT20 for a few days and compare the TVOC-humidity correlation before and after. This is only a proposal; nothing was changed.

**Answer:** TVOC is *not* strongly independent of the climate. It has a moderate negative monotonic relation with relative humidity (Spearman about -0.54, also for the baseline), a weak positive relation with temperature, and only a weak short-term coupling. It is not correlated with the module self-heating (Delta T).

---

## 2. When does the combo module heat up? Diagnosis of Delta T rises

### 2.1 Delta T overview

13,954 paired samples: mean 6.37 degC, median 6.54, std 0.69, min 4.08, max 9.25.

### 2.2 Is Delta T higher when the room is cold?

Correlation of Delta T with AHT20 temperature: **Pearson r = +0.098, Spearman rho = +0.032**. There is no meaningful overall relation, and the sign is slightly positive (warmer, not colder).

| AHT20 temp | n | Delta T mean | median | P95 | max | min |
|---|---|---|---|---|---|---|
| < 22 degC | 792 | 6.094 | 5.93 | 7.821 | 9.25 | 4.88 |
| 22-23 degC | 1,784 | 6.174 | 6.26 | 7.380 | 9.05 | 4.78 |
| 23-24 degC | 1,370 | 6.556 | 6.70 | 7.110 | 7.36 | 4.22 |
| 24-25 degC | 932 | 6.115 | 6.73 | 7.140 | 7.34 | 4.08 |
| 25-26 degC | 2,077 | 6.527 | 6.75 | 7.030 | 7.19 | 4.14 |
| 26-27 degC | 3,489 | 6.429 | 6.58 | 7.060 | 7.23 | 5.22 |
| 27-28 degC | 1,918 | 6.413 | 6.48 | 7.160 | 7.36 | 5.41 |
| 28-29 degC | 507 | 6.123 | 6.02 | 6.770 | 6.89 | 5.66 |
| >= 29 degC | 1,085 | 6.465 | 6.30 | 7.950 | 8.22 | 4.87 |

The maxima above 8 degC occur both in the coldest bin (9.25 degC) and in the warmest bin (8.22 degC at about 30 degC on 12-13). The medians of all bins lie between 5.93 and 6.75 degC. **A cold room by itself does not raise Delta T.**

### 2.3 Cooling / warming rate and thermal lag

Rate = change of AHT20 temperature per hour over the window, on 5-minute means.

| Window | Delta T vs rate: Pearson / Spearman | Change of Delta T over the same window vs rate: Pearson / Spearman |
|---|---|---|
| 15 min | -0.081 / -0.169 | -0.287 / -0.040 |
| 30 min | -0.102 / -0.180 | -0.277 / -0.044 |
| 1 h | -0.120 / -0.193 | -0.271 / -0.082 |
| 2 h | -0.138 / -0.210 | -0.244 / -0.100 |

The negative sign means Delta T tends to be larger while the room is cooling, which fits thermal lag. The effect is weak overall. It is clear in individual fast-cooling events: when the 30-minute rate is <= -1.0 degC/h (43 bins), Delta T averages 6.70 degC against 6.37 degC otherwise.

Example, 12-20 morning: from 07:56 to 08:00 the AHT20 fell from 23.93 to 22.17 degC while the AHT21 went from 28.43 to 28.81 degC, and Delta T rose from 4.50 to 6.64 degC. The room air cooled, the combo module / case did not.

### 2.4 Time of day, light, humidity, TVOC

| Hour (UTC+8) | Delta T mean | Delta T median | AHT20 temp mean | lux mean |
|---|---|---|---|---|
| 00 | 6.328 | 6.670 | 25.50 | 2.10 |
| 01 | 6.275 | 6.680 | 25.28 | 0.37 |
| 02 | 6.154 | 6.620 | 25.09 | 0.00 |
| 03 | 6.117 | 6.590 | 24.89 | 0.00 |
| 04 | 6.079 | 6.580 | 24.68 | 0.00 |
| 05 | 6.087 | 6.610 | 24.57 | 0.07 |
| 06 | 6.128 | 6.170 | 24.66 | 0.07 |
| 07 | 6.303 | 6.550 | 24.84 | 0.78 |
| 08 | 6.200 | 6.190 | 24.94 | 3.88 |
| 09 | 6.283 | 6.270 | 25.13 | 9.44 |
| 10 | 6.320 | 6.380 | 25.34 | 10.97 |
| 11 | 6.290 | 6.295 | 25.50 | 11.72 |
| 12 | 6.229 | 6.200 | 25.66 | 8.51 |
| 13 | 6.259 | 6.220 | 25.83 | 11.01 |
| 14 | 6.281 | 6.270 | 26.24 | 12.17 |
| 15 | 6.163 | 6.135 | 26.41 | 10.66 |
| 16 | 6.275 | 6.170 | 26.46 | 9.48 |
| 17 | 6.714 | 6.710 | 26.43 | 4.13 |
| 18 | 6.938 | 6.860 | 26.34 | 0.07 |
| 19 | 6.848 | 6.870 | 26.22 | 0.34 |
| 20 | 6.820 | 6.850 | 26.15 | 0.91 |
| 21 | 6.636 | 6.835 | 26.03 | 3.75 |
| 22 | 6.673 | 6.850 | 26.01 | 3.75 |
| 23 | 6.483 | 6.740 | 25.64 | 3.68 |

Delta T is highest in the evening (17:00-21:00 mean 6.83 degC) and lowest in the early morning (02:00-06:00 mean 6.11 degC). Several rises start around 17:00 (12-16, 12-17, 12-22), and on 12-22 16:26-17:37 the rise happened while the room was *warming* slightly (+0.11 degC).

Other correlations with Delta T: AHT20 humidity r = 0.113, lux r = 0.157 (Spearman -0.095), TVOC r = -0.045, Delta RH r = -0.679. Light is not a consistent driver: the mean Delta T is 6.30 degC when lux >= 1 and 6.40 degC when lux < 1.

One clear light-linked change of the opposite kind: on **12-20 01:18-01:20** lux fell from 11.7 to 0 and Delta T dropped from 6.94 to 4.83 degC within about 6 minutes (AHT21 32.10 -> 30.44 degC, AHT20 25.16 -> 25.61 degC). Delta T then stayed low (mean 4.32 degC, min 4.08) from 01:25 to 07:55. Something reduced the heat reaching the combo module at that moment; the data do not record what.

### 2.5 SoC temperature reference

At 2026-12-23 07:22-07:23 the SoC sensor (`/sys/class/thermal/thermal_zone0`, `cpu_thermal`) read 50.7, 49.5 and 47.2 degC within 4 seconds (CPU frequency 1.296 GHz, then 480 MHz, governor `ondemand`). At the same time the AHT20 room temperature was about 23.5 degC and the AHT21 about 30.6 degC. The SoC runs roughly 24-27 degC above room temperature, so the board is a strong local heat source; how much of it reaches the combo module depends on load, airflow and thermal contact, none of which is logged. No SoC temperature history is stored, so this is a single reference point.

### 2.6 Sudden Delta T rises

Detection: 5-sample rolling median of Delta T; a rise event is a period where this median is at least 1.0 degC above its value 30 minutes earlier. 15 events were found.

| # | Rise start | Peak time | Delta T before -> raw peak | Rise | AHT20 at peak | AHT21 at peak | AHT20 change over rise | AHT21 change over rise | AHT20 rate at peak, 30 min / 1 h / 2 h (degC/h) | lux | TVOC | Main cause |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 12-13 17:29 | 12-13 18:20:42 | 5.92 -> 8.22 | 2.17 | 30.07 | 38.29 | -0.26 | +1.61 | -0.16 / -0.30 / -0.18 | 0.0 | 122 | AHT21 warming |
| 2 | 12-14 00:21 | 12-14 01:11:42 | 4.92 -> 6.83 | 1.87 | 28.47 | 35.30 | -1.09 | +0.76 | -1.70 / -1.17 / -0.80 | 0.0 | 414 | room cooling + AHT21 warming |
| 3 | 12-14 21:57 | 12-14 22:30:24 | 6.09 -> 7.34 | 1.19 | 27.45 | 34.79 | -1.41 | -0.28 | -2.36 / -1.26 / -0.76 | 0.0 | 355 | room cooling (lag) |
| 4 | 12-16 08:40 | 12-16 09:24:24 | 5.86 -> 7.14 | 1.24 | 25.53 | 32.67 | +0.15 | +1.46 | +0.18 / +0.34 / +0.28 | 3.3 | 313 | AHT21 warming |
| 5 | 12-16 19:59 | 12-16 20:48:24 | 6.08 -> 7.21 | 1.11 | 26.80 | 34.01 | +0.48 | +1.53 | +0.04 / +0.45 / -0.11 | 0.0 | 78 | AHT21 warming |
| 6 | 12-20 00:39 | 12-20 01:14:24 | 5.36 -> 6.95 | 1.53 | 25.41 | 32.36 | -0.37 | +1.23 | -0.54 / -0.53 / -0.27 | 11.7 | 6 | AHT21 warming (fell back at 01:20) |
| 7 | 12-20 07:21 | 12-20 08:00:24 | 4.18 -> 6.64 | 2.31 | 22.17 | 28.81 | -1.20 | +1.01 | -3.72 / -1.93 / -1.05 | 0.0 | 5 | room cooling (lag) |
| 8 | 12-20 15:58 | 12-20 16:27:55 | 6.79 -> 8.15 | 1.30 | 22.88 | 31.03 | +0.24 | +1.36 | +0.64 / +0.09 / -0.25 | 35.8 | 144 | AHT21 warming |
| 9 | 12-20 18:09 | 12-20 18:31:01 | 6.72 -> 9.05 | 2.03 | 22.06 | 31.11 | -0.09 | +2.29 | -0.34 / -0.38 / -0.44 | 0.0 | 177 | AHT21 warming |
| 10 | 12-20 21:59 | 12-20 22:39:00 | 6.66 -> 9.25 | 2.38 | 21.28 | 30.53 | -0.11 | +2.21 | -0.14 / -0.17 / -0.20 | 0.0 | n/a | AHT21 warming |
| 11 | 12-21 06:53 | 12-21 07:34:28 | 5.54 -> 6.68 | 1.09 | 21.19 | 27.87 | -0.20 | +0.74 | -0.42 / -0.23 / -0.24 | 1.7 | 727 | AHT21 warming |
| 12 | 12-21 08:49 | 12-21 09:58:28 | 5.44 -> 7.07 | 1.45 | 22.10 | 29.17 | +0.11 | +1.63 | -0.02 / +0.14 / +0.26 | 3.3 | 275 | AHT21 warming |
| 13 | 12-22 06:12 | 12-22 07:20:28 | 4.87 -> 6.85 | 1.94 | 21.62 | 28.47 | -0.41 | +1.53 | -0.34 / -0.34 / -0.23 | 0.8 | 244 | AHT21 warming |
| 14 | 12-22 08:12 | 12-22 08:44:28 | 5.51 -> 7.00 | 1.39 | 22.17 | 29.17 | +0.01 | +1.53 | +0.08 / +0.43 / +0.16 | 3.3 | 189 | AHT21 warming |
| 15 | 12-22 16:26 | 12-22 17:37:28 | 5.74 -> 7.32 | 1.56 | 24.10 | 31.42 | +0.11 | +1.71 | +0.18 / +0.15 / +0.16 | 0.0 | 68 | AHT21 warming |

Notes:

- Event 10 contains the 19-minute data gap (22:16-22:35). The last sample before the gap (22:16) had Delta T 6.73 and AHT21 28.01 degC; the first sample after it (22:35) had Delta T 8.84 and AHT21 30.14 degC. `room-iot.service` was not restarted in that window (its last start was 2026-12-20 23:09:27), so the rise happened while logging was interrupted; the cause is not recorded.
- Events 9 and 10 are the only ones that reach 9 degC, both on the cold evening of 12-20 (AHT20 21-22 degC), and both are AHT21 warming events, not cooling lag.
- Seven events happened with AHT20 below 22.5 degC, but others happened at 25-30 degC.

**Answer to "it seems to jump when it is too cold":** partly. The two record peaks were on the cold evening of 12-20, and fast cooling of the room does widen the gap through thermal lag. But cold alone does not raise Delta T (r = +0.10), the cold nights of 12-21 and 12-22 had low night-time Delta T (about 5.0-5.4 degC), and the dominant pattern in the sudden rises is the AHT21 warming by 1-2.3 degC while the room stays almost unchanged. That points to changes in the heat produced by or delivered to the board/module (load, airflow, contact), which the current data cannot identify directly.

---

## 3. Why the AHT21 alone cannot be calibrated to replace the AHT20

### 3.1 Distribution of the offsets (13,954 paired samples)

| Statistic | Delta T = AHT21 - AHT20 (degC) | Delta RH = AHT21 - AHT20 (%RH) |
|---|---|---|
| mean | 6.373 | -16.826 |
| median | 6.540 | -16.500 |
| std | 0.688 | 2.152 |
| IQR | 0.990 | 3.210 |
| min | 4.080 | -22.070 |
| P5 | 5.190 | -20.310 |
| P95 | 7.130 | -13.700 |
| max | 9.250 | -11.330 |
| span (max - min) | 5.170 | 10.740 |

Daily median Delta T ranged from 6.02 degC (12-21) to 7.05 degC (12-23). The rolling 24 h median ranged from 5.84 degC (2026-12-22 16:39) to 7.11 degC (2026-12-13 21:29).

Correlation AHT21 vs AHT20: temperature Pearson 0.958, humidity Pearson 0.942. The two track each other, but the offset between them is not constant.

### 3.2 Calibration models for temperature (target: AHT20 temp)

| Model | Parameters | R^2 | MAE | RMSE | P95 abs error | Max abs error |
|---|---|---|---|---|---|---|
| Fixed offset, median | AHT21 - 6.54 | - | 0.538 | 0.708 | 1.450 | 2.710 |
| Fixed offset, mean | AHT21 - 6.373 | - | 0.550 | 0.688 | 1.389 | 2.877 |
| Linear regression | 0.8910 x AHT21 + (-2.8894) | 0.918 | 0.522 | 0.637 | 1.243 | 3.033 |
| Multi-variable | 0.8726 x AHT21 temp + 0.0500 x AHT21 hum - 4.5231 | 0.926 | 0.502 | 0.605 | 1.094 | 2.618 |

These are in-sample errors. A calibration would be fitted on past data and used later, so the models were also fitted on the first half and tested on the second half (split 2026-12-18 12:00; train 7,057 samples, test 6,897 samples):

| Model (fit on first half) | Test MAE | Test RMSE | Test P95 | Test max |
|---|---|---|---|---|
| Fixed offset (train median 6.61) | 0.646 | 0.868 | 2.200 | 2.640 |
| Linear regression | 0.595 | 0.738 | 1.781 | 2.982 |
| Multi-variable | 0.585 | 0.720 | 1.686 | 2.633 |

Even the best model is off by more than 1.6 degC in 5 % of the later samples, and by up to about 2.6-3.0 degC. For comparison, the AHT20 accuracy is +/-0.3 degC typical.

Daily bias of the fixed median offset (AHT21 - 6.54 - AHT20): +0.16 (12-13), -0.58 (12-21), +0.50 (12-23). The offset moves by more than 1 degC from day to day.

### 3.3 Humidity and the psychrometric effect

| Model (target: AHT20 hum) | R^2 | MAE | RMSE | P95 | Max |
|---|---|---|---|---|---|
| Fixed offset, median (AHT21 hum + 16.5) | - | 1.761 | 2.176 | 4.150 | 5.570 |
| Linear regression: 1.2638 x AHT21 hum + 5.0959 | 0.887 | 1.529 | 1.859 | 3.253 | 6.811 |
| Multi-variable: 1.2544 x AHT21 hum + 0.0749 x AHT21 temp + 3.1170 | 0.888 | 1.525 | 1.850 | 3.357 | 6.835 |

Out-of-sample (same split): fixed offset test MAE 1.910, P95 4.750; linear test MAE 1.797, P95 4.847; multi-variable test MAE 1.831, P95 5.328.

Why humidity drops so much: relative humidity is the ratio of the actual vapour pressure to the saturation vapour pressure, and the saturation vapour pressure rises by roughly 6-7 % per degC. If the air around the AHT21 holds the same water vapour as the room but is about 6.4 degC warmer, its RH must be much lower. Computing the RH that the AHT20 air would have if heated to the AHT21 temperature at constant absolute humidity gives a mean of **43.27 %RH**, while the AHT21 actually read **44.47 %RH** (difference mean +1.20 %RH). So the RH drop (Delta RH mean -16.83 %RH) is explained almost entirely by the local heating. Delta RH vs Delta T: slope -2.12 %RH per degC, R^2 0.461.

Does converting to dew point or absolute humidity remove the problem?

| Quantity | AHT21 - AHT20 mean | median | std | P5 | P95 | min | max | Pearson |
|---|---|---|---|---|---|---|---|---|
| Dew point (degC) | 0.767 | 0.796 | 0.190 | 0.387 | 1.010 | 0.170 | 1.591 | 0.998 |
| Absolute humidity (g/m^3) | 0.423 | 0.437 | 0.187 | 0.100 | 0.687 | -0.041 | 1.354 | 0.999 |

They match much better than RH (correlation about 0.998), but the AHT21 still reads slightly moister, and that offset drifts: daily mean dew-point difference 1.11 degC (12-13), 0.57-0.62 degC (12-20 to 12-22), 0.80 degC (12-23). After removing a fixed 0.796 degC dew-point offset the MAE is 0.145 degC and the max error 0.795 degC. So dew point from the AHT21 is usable as a rough moisture indicator after correction, but it is not a stable replacement.

---

## 4. DHT11 (op0-dht) vs AHT20 (op0-roomiot)

- Overlap: **2026-12-13 14:17:41 to 2026-12-23 07:14:28** (232.95 h, 9.71 d).
- Each AHT20 sample was matched to the nearest DHT11 sample within +/-60 s: **13,963 of 13,963 matched** (largest time difference 34 s, median 15 s).

| Statistic | DHT11 - AHT20 temperature (degC) | DHT11 - AHT20 humidity (%RH) |
|---|---|---|
| mean | 0.023 | -6.912 |
| median | -0.040 | -7.000 |
| std | 0.369 | 0.881 |
| min | -1.090 | -9.790 |
| P5 | -0.510 | -8.060 |
| P95 | 0.670 | -5.410 |
| max | 1.320 | -3.490 |

Correlation DHT11 vs AHT20: temperature Pearson 0.9940 / Spearman 0.9942; humidity Pearson 0.9873 / Spearman 0.9773.

Resolution (quantization):

| Series | Unique values | Smallest step |
|---|---|---|
| DHT11 temp | 92 | 0.1 degC |
| DHT11 hum | 25 | 1 %RH (integer values only) |
| AHT20 temp | 919 | 0.01 degC |
| AHT20 hum | 2,198 | 0.01 %RH |

Drift over time (daily means):

| Day | n | Temp diff mean | Temp diff median | Hum diff mean | AHT20 temp mean |
|---|---|---|---|---|---|
| 12-13 | 586 | -0.481 | -0.52 | -7.129 | 30.10 |
| 12-14 | 1,437 | -0.383 | -0.37 | -6.710 | 28.36 |
| 12-15 | 1,440 | -0.159 | -0.13 | -7.038 | 26.34 |
| 12-16 | 1,439 | -0.054 | -0.06 | -7.572 | 25.97 |
| 12-17 | 1,440 | -0.067 | -0.08 | -7.103 | 26.25 |
| 12-18 | 1,437 | -0.096 | -0.09 | -7.495 | 26.79 |
| 12-19 | 1,440 | -0.170 | -0.07 | -7.187 | 26.49 |
| 12-20 | 1,434 | 0.154 | 0.27 | -5.600 | 23.30 |
| 12-21 | 1,439 | 0.593 | 0.55 | -6.722 | 22.40 |
| 12-22 | 1,437 | 0.484 | 0.46 | -6.822 | 23.06 |
| 12-23 | 434 | 0.400 | 0.41 | -6.455 | 23.75 |

- The temperature difference moved by about 1.07 degC (daily means -0.48 -> +0.59). A straight-line fit gives +0.10 degC per day.
- The difference is strongly related to room temperature over the whole period (Pearson -0.818), but the room also cooled over the same days, so time and temperature are mixed. Inside single days the relation is weaker (within-day Pearson -0.297), and the daily slopes vary in sign.
- Temperature difference by AHT20 temperature: 21-22 degC: +0.43; 22-23: +0.49; 25-26: -0.06; 27-28: -0.21; 29-31: -0.46.
- Earlier comparison (2026-12-13 14:17 to 12-14 09:49) gave -0.44 degC; recomputed on the matched samples up to 12-14 09:49: -0.438 degC (std 0.294). The later data show that this offset did not stay constant.
- Humidity difference by AHT20 humidity: 49-55 %RH: -6.59; 60-65: -6.89; 70-76: -7.47. The dry bias grows slightly at higher humidity.

---

## 5. Engineering conclusion: why the AHT20 is necessary

1. **The AHT21 offset is large and not constant.** Mean +6.37 degC, range 4.08-9.25 degC. It changes within minutes when the AHT21 warms up or the room cools quickly (Section 2). No fixed or linear correction stays accurate: out-of-sample P95 error 1.7-2.2 degC.
2. **The AHT21 humidity is distorted by that heating** (mean -16.8 %RH, range 10.7 %RH wide). Corrected humidity is still off by about 1.5-1.9 %RH on average and up to 5-7 %RH.
3. **The ENS160 compensation already depends on the AHT21**, and TVOC keeps a moderate humidity dependence (Section 1). Using the AHT21 as the room reference would mix air-quality compensation and room climate in one heated spot.
4. **The DHT11 is closer in temperature but not stable enough**: its offset moved by about 1 degC in ten days, its humidity is about 6.9 %RH low, and it only resolves 1 %RH.
5. **The AHT20 is placed on a lead away from the SoC and the ENS160 heater** and reads the room air directly, with 0.01 degC / 0.01 %RH resolution. It is the reference for the Temp & Humidity page, `/api/*` and AC detection.

### Common embedded approaches to thermal isolation, compared

| Approach | How it works | Pros | Cons | Fit here |
|---|---|---|---|---|
| Separate sensor on a cable (current AHT20) | Put the sensor 20-30 cm away from heat sources | Simple, direct room reading, no model needed | Extra wiring, second bus because of the shared 0x38 address | **Used; works** |
| Fixed offset / calibration curve | Subtract a constant or fit a regression | No hardware change | Fails when the offset varies (Section 3) | Not sufficient for the AHT21 |
| Model-based compensation | Estimate self-heating from SoC temperature, CPU load or current, then correct | Can track load changes | Needs extra logged signals and tuning; misses airflow and contact changes | Possible research option; SoC temperature is not logged now |
| Duty-cycled measurement | Power the sensor or board down between samples to reduce self-heating | Low average power | Does not help with heat from other parts (ENS160 heater, SoC) | Limited benefit |
| Airflow / enclosure design | Vents, separation of the sensor compartment, keep the sensor upstream of heat | Passive and robust | Mechanical redesign | Good complement |
| Remote wireless sensor node | Separate MCU + sensor sends readings by radio | Complete isolation | More hardware and power management | Overkill for one room |

---

## Appendix: reproducibility

- Snapshot: `sqlite3 data/sensord/history.db ".backup ..."`, copied off the board; `PRAGMA integrity_check` = ok.
- Pairing: `pandas.merge_asof(..., direction="nearest", tolerance=30)` on the AHT21 timeline; DHT11 with tolerance 60 s on the AHT20 timeline.
- Correlations: Pearson on values, Spearman on average ranks.
