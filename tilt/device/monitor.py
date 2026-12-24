# EG800Z EVB V1.0 + replacement MPU6050. Continuous serial monitor.
# Same wiring: VCC=3.3V, GND, SCL=17, SDA=16, AD0=GND.
# Copy monitor.py and alarm.py to /usr. Cloud reporting is optional.
from usr.alarm import TiltAlarm
import machine
from machine import I2C, Pin
import utime
import math

Z_OFFSET_G = -0.1819  # Estimated for replacement sensor only.
Z_SCALE = 1.0176
GRAVITY = 9.80665
SAMPLE_MS = 100
DISPLAY_MS = 500
RUN_SECONDS = 0  # 0: continuous; set e.g. 60 for a bounded run.
ALARM_ON_DEG = 30.0
ALARM_OFF_DEG = 20.0
ALARM_HOLD_MS = 1000
ANGLE_RATE_LIMIT_DPS = 10.0  # Conservative slow-motion screen, not an accuracy guarantee.
MONITOR_VERSION = '11.0-gap-guard'
REFERENCE_RETRY_SAMPLES = 20


def signed16(high, low):
    value = (high << 8) | low
    return value - 65536 if value >= 32768 else value


def length(vector):
    return math.sqrt(sum(v * v for v in vector))


def relative_angle(first, second):
    denominator = length(first) * length(second)
    if denominator < 0.001:
        return None
    cosine = sum(a * b for a, b in zip(first, second)) / denominator
    return math.acos(max(-1.0, min(1.0, cosine))) * 180.0 / math.pi


def accel_angles(acceleration):
    ax, ay, az = acceleration
    if length(acceleration) < 0.001:
        return None, None
    roll = math.atan2(ay, az) * 180.0 / math.pi
    pitch = math.atan2(-ax, math.sqrt(ay * ay + az * az)) * 180.0 / math.pi
    return roll, pitch


def decode(data):
    if len(data) != 14:
        raise ValueError('Expected 14 sensor bytes')
    values = [signed16(data[i], data[i + 1]) for i in range(0, 14, 2)]
    raw_acc = values[:3]
    raw_temp = values[3]
    raw_gyro = values[4:]
    sensor_acc = [v / 4096.0 for v in raw_acc]  # +/-8g
    corrected_acc = sensor_acc[:]
    corrected_acc[2] = (corrected_acc[2] - Z_OFFSET_G) / Z_SCALE
    gyro = [v / 131.0 for v in raw_gyro]  # +/-250dps
    return {
        'raw_acc': raw_acc, 'raw_temp': raw_temp, 'raw_gyro': raw_gyro,
        'sensor_acc': sensor_acc, 'acc': corrected_acc, 'gyro': gyro,
        'temp': raw_temp / 340.0 + 36.53,
        'acc_clip': any(v in (-32768, 32767) for v in raw_acc),
        'gyro_clip': any(v in (-32768, 32767) for v in raw_gyro),
        'hex': ''.join('%02X' % v for v in data),
    }


def fmt(value):
    return 'NA' if value is None else '%.2f' % value


def xyz(label, values):
    print('%s X=%+.4f Y=%+.4f Z=%+.4f' % (label, values[0], values[1], values[2]))


class MotionSensor:
    def __init__(self):
        self.bus = I2C(I2C.I2C1, I2C.STANDARD_MODE)
        self.address = None
        for candidate in (0x68, 0x69):
            data = bytearray(1)
            try:
                result = self.bus.read(candidate, bytearray([0x75]), 1, data, 1, 0)
                if result == 0 and data[0] == 0x68:
                    self.address = candidate
                    break
            except OSError:
                pass
        if self.address is None:
            raise RuntimeError('MPU6050 not found')
        for register, value in ((0x6B, 1), (0x6C, 0), (0x1A, 3),
                                (0x19, 9), (0x1B, 0), (0x1C, 0x10)):
            result = self.bus.write(self.address, bytearray([register]), 1,
                                    bytearray([value]), 1)
            if result != 0:
                raise OSError('I2C configuration write failed')
            utime.sleep_ms(20)
            actual = self.read(register, 1)[0]
            if actual != value:
                raise ValueError('Config readback mismatch: reg=0x%02X' % register)
        utime.sleep_ms(200)
        print('SENSOR: ADDRESS=0x%02X WHO_AM_I=0x68 BUS=I2C1 ACC_RANGE=8g GYRO_RANGE=250dps'
              % self.address)

    def read(self, register, count):
        data = bytearray(count)
        if self.bus.read(self.address, bytearray([register]), 1, data, count, 0) != 0:
            raise OSError('I2C read failed at register 0x%02X' % register)
        return data

    def sample(self):
        # Atomic burst: acceleration XYZ, temperature, angular velocity XYZ.
        return decode(self.read(0x3B, 14))


def reference_statistics(samples):
    acc_mean = [sum(s['acc'][i] for s in samples) / len(samples) for i in range(3)]
    gyro_mean = [sum(s['gyro'][i] for s in samples) / len(samples) for i in range(3)]
    acc_span = max(max(s['acc'][i] for s in samples) - min(s['acc'][i] for s in samples)
                   for i in range(3))
    gyro_span = max(max(s['gyro'][i] for s in samples) - min(s['gyro'][i] for s in samples)
                    for i in range(3))
    clipped = any(s['acc_clip'] or s['gyro_clip'] for s in samples)
    valid = (not clipped and 0.85 <= length(acc_mean) <= 1.15
             and acc_span <= 0.10 and gyro_span <= 5.0
             and length(gyro_mean) <= ANGLE_RATE_LIMIT_DPS)
    return acc_mean, gyro_mean, acc_span, gyro_span, valid


def print_reference(acc_mean, gyro_mean, acc_span, gyro_span, valid):
    xyz('REFERENCE_ACC_G:', acc_mean)
    xyz('GYRO_BIAS_CANDIDATE_DPS:', gyro_mean)
    print('REFERENCE_CHECK: NORM=%.3f ACC_SPAN=%.3f GYRO_SPAN=%.3f VALID=%s'
          % (length(acc_mean), acc_span, gyro_span, str(valid)))


def get_reference(sensor):
    print('Keep sensor fixed IN ITS NORMAL POSITION and release hands.')
    for remaining in (3, 2, 1):
        print('REFERENCE_START_IN:', remaining)
        utime.sleep(1)
    samples = []
    for _ in range(40):
        samples.append(sensor.sample())
        utime.sleep_ms(50)
    acc_mean, gyro_mean, acc_span, gyro_span, valid = reference_statistics(samples)
    print_reference(acc_mean, gyro_mean, acc_span, gyro_span, valid)
    if not valid:
        print('REFERENCE_REJECTED: automatic retry enabled. Put down sensor in NORMAL POSITION.')
        return None, [0.0, 0.0, 0.0], False
    print('REFERENCE_ACCEPTED: normal position learned; gyro bias estimated.')
    return acc_mean, gyro_mean, True


def display(number, elapsed, dt, sample, bias, zero_valid, roll, pitch, tilt, quality, alarm):
    acc = sample['acc']
    gyro_zero = [v - b for v, b in zip(sample['gyro'], bias)] if zero_valid else None
    print('\n[%05d TIME=%.2fs SAMPLE_DT=%.3fs]' % (number, elapsed, dt))
    print('RAW: ACC=%s TEMP=%d GYRO=%s HEX=%s'
          % (str(sample['raw_acc']), sample['raw_temp'], str(sample['raw_gyro']), sample['hex']))
    xyz('ACC_SENSOR_G:', sample['sensor_acc'])
    xyz('ACC_Z_CORRECTED_G:', acc)
    xyz('ACC_Z_CORRECTED_MPS2:', [v * GRAVITY for v in acc])
    print('ACC_NORM_G: SENSOR=%.4f Z_CORRECTED=%.4f'
          % (length(sample['sensor_acc']), length(acc)))
    xyz('GYRO_SENSOR_DPS:', sample['gyro'])
    print('GYRO_SENSOR_NORM_DPS: %.4f' % length(sample['gyro']))
    if gyro_zero is not None:
        xyz('GYRO_ZEROED_DPS:', gyro_zero)
        xyz('GYRO_ZEROED_RADPS:', [v * math.pi / 180.0 for v in gyro_zero])
        print('GYRO_ZEROED_NORM_DPS: %.4f' % length(gyro_zero))
    else:
        print('GYRO_ZEROED_DPS: NA (waiting for a stable reference)')
    print('TEMP_CHIP_C: %.2f' % sample['temp'])
    print('ACC_ANGLE_EST_DEG: ROLL=%s PITCH=%s TILT_FROM_START=%s'
          % (fmt(roll), fmt(pitch), fmt(tilt)))
    print('STATUS: ANGLE_QUALITY=%s ACC_CLIP=%s GYRO_CLIP=%s REF_VALID=%s ALARM=%s'
          % (quality, str(sample['acc_clip']), str(sample['gyro_clip']),
             str(zero_valid), str(alarm)))


def main():
    print('=== MPU6050 local alarm + cloud monitor; Ctrl-C stops ===')
    print('MONITOR_VERSION:', MONITOR_VERSION)
    print('Z correction belongs to replacement sensor; X/Y are not fully calibrated.')
    print('Temperature is chip temperature; angles are estimates from acceleration.')
    print('No absolute compass heading, reliable speed or displacement is available here.')
    result = machine.io_set_volt(1)
    if result is False or result == -1:
        raise RuntimeError('3.3V IO configuration failed')
    led = Pin(Pin.GPIO11, Pin.OUT, Pin.PULL_DISABLE, 0)
    cloud = None
    try:
        print('LED_SELF_TEST: onboard D3 flashes twice, then stays off until alarm.')
        for _ in range(2):
            led.write(1)
            utime.sleep_ms(200)
            led.write(0)
            utime.sleep_ms(200)
        sensor = MotionSensor()
        reference, bias, zero_valid = get_reference(sensor)
        try:
            from usr.cloud_link import CloudLink
            cloud = CloudLink('/usr/cloud_config.json')
            cloud.start()
            print('CLOUD_WORKER_STARTED: local monitoring continues independently.')
        except Exception as exc:
            print('CLOUD_DISABLED:', exc)
        filtered = reference[:] if reference is not None else None
        guard = TiltAlarm(utime.ticks_diff, ALARM_ON_DEG, ALARM_OFF_DEG, ALARM_HOLD_MS)
        started = utime.ticks_ms()
        previous = started
        last_display = started
        last_reference_check = started
        reference_samples = []
        number = 0
        if zero_valid:
            print('READY_FOR_TILT: hold a changed tilt >=30deg for 1s; return <=20deg to clear.')
        else:
            print('WAIT_STILL_FOR_REFERENCE: measurements only; alarm waits for a stable normal pose.')
        actual_led = False
        while True:
            loop_started = utime.ticks_ms()
            elapsed_ms = utime.ticks_diff(loop_started, started)
            if RUN_SECONDS > 0 and elapsed_ms >= RUN_SECONDS * 1000:
                break
            try:
                sample = sensor.sample()
            except OSError:
                # A transient bus fault must not clear the LED or prolong a candidate.
                guard.update(utime.ticks_ms(), None)
                if cloud is not None:
                    cloud.update(None, guard.active, None, False, actual_led)
                print('SENSOR_READ_FAILED: holding last LED state')
                utime.sleep_ms(SAMPLE_MS)
                continue
            now = utime.ticks_ms()
            dt = utime.ticks_diff(now, previous) / 1000.0
            previous = now
            acc = sample['acc']
            if reference is None:
                reference_samples.append(sample)
                if len(reference_samples) > REFERENCE_RETRY_SAMPLES:
                    reference_samples.pop(0)
                if (len(reference_samples) == REFERENCE_RETRY_SAMPLES and
                        utime.ticks_diff(now, last_reference_check) >= 1000):
                    acc_mean, gyro_mean, acc_span, gyro_span, valid = reference_statistics(reference_samples)
                    last_reference_check = now
                    if valid:
                        reference, bias, zero_valid = acc_mean, gyro_mean, True
                        filtered = reference[:]
                        print_reference(acc_mean, gyro_mean, acc_span, gyro_span, True)
                        print('REFERENCE_ACCEPTED: normal position learned automatically.')
                        print('READY_FOR_TILT: slowly tilt >=30deg, STOP MOVING and hold for 2-3 seconds.')
                        reference_samples = []
                    else:
                        print('WAIT_STILL_FOR_REFERENCE: ACC_SPAN=%.3f GYRO_SPAN=%.3f NORM=%.3f'
                              % (acc_span, gyro_span, length(acc_mean)))
            gyro_for_screen = [v - b for v, b in zip(sample['gyro'], bias)] if zero_valid else sample['gyro']
            fast_rotation = length(gyro_for_screen) > ANGLE_RATE_LIMIT_DPS
            quasi_static = (not sample['acc_clip'] and not sample['gyro_clip']
                            and not fast_rotation and 0.8 <= length(acc) <= 1.2)
            roll, pitch, tilt = None, None, None
            if quasi_static:
                roll, pitch = accel_angles(acc)
                quality = 'QUASI_STATIC_ESTIMATE'
                if reference is not None:
                    filtered = [0.2 * v + 0.8 * old for v, old in zip(acc, filtered)]
                    tilt = relative_angle(reference, filtered)
                    if tilt is None:
                        quality = 'FILTER_VECTOR_TOO_SMALL'
                else:
                    quality = 'QUASI_STATIC_NO_REFERENCE'
            else:
                if sample['acc_clip']:
                    quality = 'ACC_CLIPPED'
                elif sample['gyro_clip']:
                    quality = 'GYRO_CLIPPED'
                elif fast_rotation:
                    quality = 'ROTATING_TOO_FAST_FOR_ACCEL_ANGLE'
                else:
                    quality = 'DYNAMIC_OR_CALIBRATION_ERROR'
            event = guard.update(now, tilt)
            alarm = guard.active
            if event:
                print('EVENT:', event)
            manual_led = cloud.get_manual_led() if cloud is not None else False
            actual_led = bool(alarm or manual_led)
            led.write(1 if actual_led else 0)
            if cloud is not None:
                cloud.update(tilt, alarm, sample['temp'],
                             zero_valid and tilt is not None, actual_led)
            if number == 0 or utime.ticks_diff(now, last_display) >= DISPLAY_MS:
                number += 1
                display(number, utime.ticks_diff(now, started) / 1000.0, dt,
                        sample, bias, zero_valid, roll, pitch, tilt, quality, alarm)
                print('LED_STATE: MANUAL=%s D3=%s LOCAL_ALARM=%s' % (str(manual_led), str(actual_led), str(alarm)))
                last_display = now
            remaining = SAMPLE_MS - utime.ticks_diff(utime.ticks_ms(), loop_started)
            if remaining > 0:
                utime.sleep_ms(remaining)
    finally:
        led.write(0)
        if cloud is not None:
            cloud.stop()


try:
    main()
except KeyboardInterrupt:
    print('\nMONITOR_STOPPED: D3 off.')
except Exception as exc:
    print('MONITOR_ERROR:', exc)
