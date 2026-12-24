# QuecPython Qth bridge. SDK/network work stays outside sensor sampling loop.
import sys
try:
    import utime
except ImportError:
    utime = None  # Host tests exercise the payload encoder only.
import _thread
try:
    import ujson as json
except ImportError:
    import json


def make_payload(ids, tilt, alarm, temperature, valid, led):
    angle_valid = bool(valid and tilt is not None and 0.0 <= tilt <= 180.0)
    value = {ids['led']: bool(led), ids['alarm']: bool(alarm),
             ids['angle_valid']: angle_valid}
    if temperature is not None and -40.0 <= temperature <= 85.0:
        value[ids['temperature']] = float(round(temperature, 1))
    if angle_valid:
        value[ids['tilt']] = float(round(tilt, 1))
    return value


class CloudLink:
    def __init__(self, config_path):
        with open(config_path, 'r') as file:
            self.config = json.load(file)
        for key in ('product_key', 'product_secret', 'server'):
            if not self.config.get(key):
                raise ValueError('Missing cloud configuration: ' + key)
        self.ids = self.config['ids']
        needed = ('led', 'tilt', 'alarm', 'temperature', 'angle_valid')
        assigned = [self.ids[name] for name in needed]
        if (any(type(value) is not int or not 1 <= value <= 65535 for value in assigned)
                or len(set(assigned)) != len(assigned)):
            raise ValueError('TSL IDs must be distinct positive integers')
        self.interval_ms = max(1000, int(self.config.get('report_seconds', 5)) * 1000)
        self.lock = _thread.allocate_lock()
        self.io_lock = _thread.allocate_lock()
        self.manual_led = False
        self.running = False
        self.done = True
        self.qth = None
        self.sdk_started = False
        self.urgent_sequence = 0
        self.state = make_payload(self.ids, None, False, None, False, False)

    def snapshot(self):
        self.lock.acquire()
        try:
            return self.state.copy(), self.urgent_sequence
        finally:
            self.lock.release()

    def get_manual_led(self):
        self.lock.acquire()
        try:
            return self.manual_led
        finally:
            self.lock.release()

    def update(self, tilt, alarm, temperature, valid, led):
        value = make_payload(self.ids, tilt, alarm, temperature, valid, led)
        self.lock.acquire()
        try:
            if (value[self.ids['alarm']] != self.state[self.ids['alarm']]
                    or value[self.ids['led']] != self.state[self.ids['led']]):
                self.urgent_sequence += 1
            self.state = value
        finally:
            self.lock.release()

    def _recv_tsl(self, data):
        if not self.running or not isinstance(data, dict):
            return
        led_id = self.ids['led']
        value = data.get(led_id, data.get(str(led_id)))
        if isinstance(value, (bool, int)) and value in (0, 1):
            self.lock.acquire()
            try:
                self.manual_led = bool(value)
                self.urgent_sequence += 1
            finally:
                self.lock.release()
            print('CLOUD_COMMAND: manual LED=%s; active local alarm has priority.' % str(bool(value)))
        # IDs for sensor properties are read-only; never alter local alarm from a cloud write.

    def _read_tsl(self, ids, pkg_id):
        if not self.running or self.qth is None:
            return
        value, _ = self.snapshot()
        wanted = set(str(key) for key in ids)
        reply = {key: item for key, item in value.items() if str(key) in wanted}
        if str(self.ids['tilt']) in wanted and self.ids['tilt'] not in value:
            reply[self.ids['angle_valid']] = False
        if reply:
            self.io_lock.acquire()
            try:
                result = self.qth.ackTsl(1, reply, pkg_id)
            finally:
                self.io_lock.release()
            print('CLOUD_READ_ACK:', result)

    def _dev_event(self, event, result):
        print('CLOUD_EVENT:', event, 'result:', result)

    def _prepare_sdk(self):
        try:
            import uhashlib
        except ImportError:
            import hashlib
            sys.modules['uhashlib'] = hashlib
        from usr import Qth
        required = ('init', 'setProductInfo', 'setServer', 'setEventCb',
                    'start', 'stop', 'state', 'sendTsl', 'ackTsl')
        if not all(hasattr(Qth, name) for name in required):
            raise RuntimeError('Qth API incomplete; check /usr/Qth and restart board')
        self.qth = Qth

    def _setup(self, label, method, *args):
        result = method(*args)
        print('CLOUD_' + label + ':', result)
        if result is False or result == -1:
            raise RuntimeError('Cloud setup failed: ' + label)

    def _pause(self, milliseconds):
        started = utime.ticks_ms()
        while self.running and utime.ticks_diff(utime.ticks_ms(), started) < milliseconds:
            utime.sleep_ms(100)

    def _publish(self, value):
        self.io_lock.acquire()
        try:
            return self.qth.sendTsl(1, value)
        finally:
            self.io_lock.release()

    def start(self):
        if utime is None:
            raise RuntimeError("CloudLink requires QuecPython")
        if self.running:
            raise RuntimeError('Cloud worker already started')
        _thread.stack_size(20 * 1024)
        self.running, self.done = True, False
        try:
            _thread.start_new_thread(self._worker, ())
        except Exception:
            self.running, self.done = False, True
            raise

    def _worker(self):
        try:
            import checkNet
            import sim
            while self.running:
                result = checkNet.waitNetworkReady(5)
                if result == (3, 1):
                    print('CLOUD_NETWORK_READY:', result)
                    break
                print('CLOUD_NETWORK_WAIT:', result, 'SIM_STATUS:', sim.getStatus())
                self._pause(1000)
            if not self.running:
                return
            self._prepare_sdk()
            if not self.running:
                return
            self._setup('SDK_INIT', self.qth.init)
            self._setup('PRODUCT_CONFIG', self.qth.setProductInfo,
                        self.config['product_key'], self.config['product_secret'])
            self._setup('SERVER_CONFIG', self.qth.setServer, self.config['server'])
            self._setup('CALLBACK_CONFIG', self.qth.setEventCb, {
                'devEvent': self._dev_event, 'recvTsl': self._recv_tsl,
                'readTsl': self._read_tsl, 'recvTrans': lambda value: None,
                'readTslServer': lambda server_id, value, pkg_id: None,
                'ota': {'otaPlan': lambda plans: None,
                        'fotaResult': lambda comp_no, result: None},
            })
            self._setup('SDK_START', self.qth.start)
            self.sdk_started = True
            connected_before = False
            last_report = utime.ticks_ms()
            last_wait_log = last_report
            sent_sequence = -1
            while self.running:
                connected = bool(self.qth.state())
                now = utime.ticks_ms()
                if connected:
                    if not connected_before:
                        print('CLOUD_CONNECTED: sensor properties ready to report.')
                        sent_sequence = -1
                    value, sequence = self.snapshot()
                    if (not connected_before or sequence != sent_sequence
                            or utime.ticks_diff(now, last_report) >= self.interval_ms):
                        result = self._publish(value)
                        print('CLOUD_REPORT:', value, 'result:', result)
                        last_report = now
                        if result and result != -1:
                            sent_sequence = sequence
                        else:
                            self._pause(1000)
                elif utime.ticks_diff(now, last_wait_log) >= 10000:
                    print('CLOUD_CONNECTING: local monitoring continues.')
                    last_wait_log = now
                connected_before = connected
                self._pause(200)
        except Exception as exc:
            print('CLOUD_ERROR: check network and SDK configuration')
            print('CLOUD_DISABLED: local sampling/alarm continues; save this error.')
        finally:
            if self.qth is not None and self.sdk_started:
                try:
                    if self.qth.state():
                        value, _ = self.snapshot()
                        value[self.ids['led']] = False
                        value[self.ids['angle_valid']] = False
                        value.pop(self.ids['tilt'], None)
                        self._publish(value)
                    self.qth.stop()
                except Exception as exc:
                    print('CLOUD_STOP_ERROR:', exc)
            self.running, self.done = False, True
            print('CLOUD_WORKER_STOPPED')

    def stop(self):
        self.running = False
        started = utime.ticks_ms()
        while not self.done and utime.ticks_diff(utime.ticks_ms(), started) < 6500:
            utime.sleep_ms(100)
        if not self.done:
            print('CLOUD_STOP_PENDING: restart board before starting another cloud session.')
