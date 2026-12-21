"""Random numbers: the browser demo must consume exactly the same streams."""

import math

import pytest

from toilet_research.rng import Rng, make_stream, sampler, stream_seed

# produced by the canonical JavaScript mulberry32 in node
JS_REFERENCE = {
    0: [0.26642920868471265, 0.0003297457005828619, 0.22327202744781971, 0.1462021479383111,
        0.46732782293111086, 0.5450490827206522],
    123456789: [0.2577907438389957, 0.9707721115555614, 0.7853280142880976, 0.20616457983851433,
                0.30307188746519387, 0.7470660470426083],
    2**32 - 1: [0.8964226141106337, 0.189478256739676, 0.7156526781618595, 0.9440599093213677,
                0.8452364315744489, 0.5391399988438934],
}


@pytest.mark.parametrize("seed", sorted(JS_REFERENCE))
def test_matches_javascript_bit_for_bit(seed):
    rng = Rng(seed)
    assert [rng.random() for _ in range(6)] == JS_REFERENCE[seed]


def test_seed_wraps_to_32_bits():
    assert [Rng(1).random() for _ in range(3)] == [Rng(1 + 2**32 * 7).random() for _ in range(3)]


def test_stream_seeds_match_javascript_shift():
    assert [stream_seed(7, i) for i in (0, 1, 2, 7, 40, 499)] == [
        2654435776, 1013904249, 3668340018, 4055616975, 1457684136, 72990043]


def test_uniform_on_unit_interval():
    rng = Rng(42)
    draws = [rng.random() for _ in range(20000)]
    assert all(0.0 <= d < 1.0 for d in draws)
    assert abs(sum(draws) / len(draws) - 0.5) < 0.01


@pytest.mark.parametrize("distribution", ["exponential", "lognormal"])
def test_service_time_sampler_has_the_asked_mean(distribution):
    rng = Rng(3)
    draw = sampler(90.0, 0.6, distribution, rng)
    values = [draw() for _ in range(40000)]
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)
    assert mean == pytest.approx(90.0, rel=0.03)
    cv = math.sqrt(var) / mean
    assert cv == pytest.approx(1.0 if distribution == "exponential" else 0.6, rel=0.05)


def test_unknown_distribution_is_rejected():
    with pytest.raises(ValueError):
        sampler(10.0, 0.5, "weibull", Rng(1))


def test_stream_counts_and_shares():
    means = (40.0, 90.0, 300.0, 300.0)
    st = make_stream(Rng(11), 3600.0, 2.0 / 60.0, 0.6, 0.2, 0.1, means, 0.6, "lognormal")
    assert 90 < len(st.t) < 150  # Poisson(120)
    assert st.t[-1] <= st.duration
    assert st.t == sorted(st.t)
    women = sum(st.female) / len(st.t)
    assert women == pytest.approx(0.6, abs=0.08)
    poop_men = sum(p for p, f in zip(st.poop, st.female) if not f) / (len(st.t) - sum(st.female))
    assert poop_men == pytest.approx(0.2, abs=0.1)


@pytest.mark.parametrize("share, mean_men, mean_women", [
    (0.0, 40.0, 90.0),   # everybody just urinates
    (1.0, 300.0, 300.0),  # everybody needs a stall
])
def test_service_time_follows_sex_and_need(share, mean_men, mean_women):
    means = (40.0, 90.0, 300.0, 300.0)
    st = make_stream(Rng(12), 20 * 3600.0, 6.0 / 60.0, 0.5, share, share, means, 0.6, "lognormal")
    men = [s for s, f in zip(st.svc, st.female) if not f]
    women = [s for s, f in zip(st.svc, st.female) if f]
    assert sum(men) / len(men) == pytest.approx(mean_men, rel=0.05)
    assert sum(women) / len(women) == pytest.approx(mean_women, rel=0.05)


def test_streams_are_deterministic_and_ordered():
    a = make_stream(Rng(5), 600.0, 0.1, 0.5, 0.1, 0.1, (40.0, 90.0, 300.0, 300.0), 0.6, "lognormal")
    b = make_stream(Rng(5), 600.0, 0.1, 0.5, 0.1, 0.1, (40.0, 90.0, 300.0, 300.0), 0.6, "lognormal")
    assert a.t == b.t and a.svc == b.svc and a.female == b.female and a.poop == b.poop
    c = make_stream(Rng(6), 600.0, 0.1, 0.5, 0.1, 0.1, (40.0, 90.0, 300.0, 300.0), 0.6, "lognormal")
    assert a.t != c.t


def test_zero_rate_gives_an_empty_stream():
    st = make_stream(Rng(5), 600.0, 0.0, 0.5, 0.1, 0.1, (40.0, 90.0, 300.0, 300.0), 0.6, "lognormal")
    assert len(st.t) == 0
