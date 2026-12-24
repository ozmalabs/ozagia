from types import SimpleNamespace

import pytest

from ozagia import native_pressure as psi


@pytest.fixture
def pressure(tmp_path, monkeypatch):
    clock = SimpleNamespace(now=0, sleeps=[])

    def sleep(seconds):
        clock.sleeps.append(seconds)
        clock.now += 12345678
        clock.update()

    clock.monotonic_ns = lambda: clock.now
    clock.sleep = sleep
    monkeypatch.setattr(psi, 'time', clock)
    monkeypatch.setattr(psi, '_ROOT', tmp_path)
    return clock


def test_capture(tmp_path, pressure):
    cpu = tmp_path / 'cpu'
    memory = tmp_path / 'memory'
    io = tmp_path / 'io'
    cpu.write_text('some avg10=3.45 total=800\nfull total=0\n')
    memory.write_text('some total=8\nfull total=6\n')
    io.write_text('some total=123\nfull total=2\n')

    def update():
        cpu.write_text('some avg10=3.45 total=800\nfull total=0\n')
        memory.write_text('some total=128\nfull total=13\n')
        io.write_text('some total=12468\n')

    pressure.update = update
    assert psi.capture(10) == [
        dict(resource='cpu', kind='some', stall_us=0, elapsed_us=12345),
        dict(resource='memory', kind='some', stall_us=120, elapsed_us=12345),
        dict(resource='memory', kind='full', stall_us=7, elapsed_us=12345),
        dict(resource='io', kind='some', stall_us=12345, elapsed_us=12345),
    ]
    assert pressure.sleeps == [0.01]


def test_unavailable(tmp_path, pressure):
    assert psi.capture() == []
    assert not pressure.sleeps
    io = tmp_path / 'io'
    io.write_text('some total=12\n')
    pressure.update = io.unlink
    assert psi.capture() == []
    assert pressure.sleeps == [1.0]


@pytest.mark.parametrize('interval', [True, 9, 60001, 10.0, '1000', None])
def test_interval(pressure, interval):
    with pytest.raises(ValueError):
        psi.capture(interval)


@pytest.mark.parametrize('data', [
    'some total=-1', 'some total=1 total=2', 'some avg10=0.00',
    'some total=1\nsome total=1', f'some total={2**64}', 'some total=1\n' + ' ' * 4096,
])
def test_invalid_sample(tmp_path, pressure, data):
    (tmp_path / 'io').write_text(data)
    with pytest.raises(ValueError):
        psi.capture()


@pytest.mark.parametrize('some,full', [(7, 4), (12354, 4), (10, 3), (10, 7)])
def test_invalid_delta(tmp_path, pressure, some, full):
    memory = tmp_path / 'memory'
    memory.write_text('some total=8\nfull total=4')
    pressure.update = lambda: memory.write_text(f'some total={some}\nfull total={full}')
    with pytest.raises(ValueError):
        psi.capture(10)


def test_stopped_clock(tmp_path, pressure):
    (tmp_path / 'cpu').write_text('some total=1')
    pressure.sleep = lambda seconds: None
    with pytest.raises(ValueError):
        psi.capture()
