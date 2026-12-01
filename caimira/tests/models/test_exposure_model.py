import typing

import numpy as np
import numpy.testing
import pytest
from dataclasses import dataclass

from caimira.calculator.models import models
from caimira.calculator.models.models import ExposureModel
from caimira.calculator.models.dataclass_utils import replace, nested_replace
from caimira.calculator.models.monte_carlo.data import expiration_distributions
from caimira.calculator.store.data_registry import DataRegistry

SAMPLE_SIZE=250_000

@dataclass(frozen=True)
class KnownNormedconcentration(models.ConcentrationModel):
    """
    A ConcentrationModel which is based on pre-known exposure concentrations and
    which therefore doesn't need other components. Useful for testing.

    Only accepts 1 infected population.
    """
    normed_concentration_function: typing.Callable = lambda x: 0
    normed_concentration_limit_function: typing.Callable = normed_concentration_function
    n_samples: int = 2 # Same for all random variables. Equals 2 for most tests here.
    _min_background_concentration: models._VectorizedFloat = 0

    def min_background_concentration(self):
        return self._min_background_concentration
    
    def removal_rate(self, time: float) -> models._PopulationMatrix:
        # Very large decay constant -> same as constant concentration
        return (np.ones(self.n_samples)*1.e50).reshape(1,-1)

    def _normed_concentration_addition_limit_by_population(self, time: float) -> models._PopulationMatrix:
        val = (self.normed_concentration_limit_function(time) * self.infected_populations[0].number
               - self.min_background_concentration()/self.normalization_factor())
        if np.any(val < 0):
            raise ValueError("The concentration limit cannot be smaller than the minimum background concentration.")
        return (np.ones(self.n_samples)*val).reshape(1,-1)

    def state_change_times(self):
        return [0., 24.]

    def _next_state_change(self, time: float): # Outdated method, see merge_requests/539
        return 24.

    def _normed_concentration_addition_by_population(self, time: float) -> models._PopulationMatrix:  # noqa
        val = (self.normed_concentration_function(time) * self.infected_populations[0].number
               - self.min_background_concentration()/self.normalization_factor())
        if np.any(val < 0):
            raise ValueError("The concentration limit cannot be smaller than the minimum background concentration.")
        return (np.ones(self.n_samples)*val).reshape(1,-1)

halftime = models.PeriodicInterval(120, 60)
populations = [
    # A simple scalar population.
    models.Population(
        number=10, presence=halftime, activity=models.Activity.types['Standing'],
        mask=models.Mask.types['Type I'], host_immunity=0.,
    ),
    # A population with some array component for η_inhale.
    models.Population(
        number=10, presence=halftime, activity=models.Activity.types['Standing'],
        mask=models.Mask(np.array([0.3, 0.35])), host_immunity=0.
    ),
    # A population with some array component for inhalation_rate.
    models.Population(
        number=10, presence=halftime, activity=models.Activity(np.array([0.51, 0.57]), 0.57),
        mask=models.Mask.types['Type I'], host_immunity=0.
    ),
]

def known_concentrations(func, func_lim=None, data_registry=DataRegistry(), _min_background_concentration=0):
    dummy_room = models.Room(50, 0.5)
    dummy_ventilation = models._VentilationBase()
    dummy_infected_population = models.InfectedPopulation(
        data_registry=data_registry,
        number=1,
        presence=halftime,
        mask=models.Mask.types['Type I'],
        activity=models.Activity.types['Standing'],
        virus=models.Virus.types['SARS_CoV_2_ALPHA'],
        expiration=models.Expiration.types['Speaking'],
        host_immunity=0.,
    )
    normed_func = lambda x: (func(x) /
        dummy_infected_population.emission_rate_per_person_when_present())
    if func_lim:
        normed_func_lim = lambda x: (func_lim(x) /
            dummy_infected_population.emission_rate_per_person_when_present())
    else:
        normed_func_lim = normed_func
    return KnownNormedconcentration(
            data_registry=data_registry, 
            room=dummy_room, 
            ventilation=dummy_ventilation,
            infected_populations=(dummy_infected_population,), 
            evaporation_factor=0.3, 
            normed_concentration_function=normed_func, 
            normed_concentration_limit_function=normed_func_lim,
            _min_background_concentration=_min_background_concentration,
        )

@pytest.mark.parametrize(
    "start, stop, min_concentration", [
        [0, 24, 0],
        [10, 12, 100],
        [0, 2, np.asarray([0, 100])],
    ]
)
def test_min_background_exposure(data_registry, cases_model, start, stop, min_concentration):
    exposed = models.Population(
        number=10, presence=halftime, activity=models.Activity.types['Standing'],
        mask=models.Mask.types['No mask'], host_immunity=0.,
    )
    cm = known_concentrations(lambda t: min_concentration, _min_background_concentration=min_concentration)

    dmin=data_registry.expiration_particle['particle_size_range']['long_range']['minimum_diameter']
    dmax=data_registry.expiration_particle['particle_size_range']['long_range']['maximum_diameter']
    
    fdep = 0.6 # average across all diameter samples, will change if we start Monte Carlo sampling the diameters
    expected_min_exposure = (stop-start)*exposed.activity.inhalation_rate*(dmax-dmin)*np.mean(fdep*min_concentration)
    model = ExposureModel(data_registry, cm, ((),), exposed, cases_model)
    assert cm.concentration(start) == np.mean(min_concentration)

    np.testing.assert_almost_equal(
        model.min_background_exposure(start,stop), expected_min_exposure, decimal=10
    )
    np.testing.assert_almost_equal(
        model.long_range_deposited_exposure_between_bounds(start,stop), expected_min_exposure, decimal=10
    )
    np.testing.assert_almost_equal(
        model.deposited_exposure_between_bounds(start,stop), expected_min_exposure, decimal=10
    )


@pytest.mark.parametrize(
    "population, cm, expected_exposure, expected_probability", [
        [populations[1], known_concentrations(lambda t: 18.),
         np.array([64.02320633, 59.45012016]), np.array([67.9503762594, 65.2366759251])],

        [populations[2], known_concentrations(lambda t: 18.),
         np.array([40.91708675, 45.73086166]), np.array([51.6749232285, 55.6374622042])],

        [populations[0], known_concentrations(lambda t: np.array([18., 36.])),
         np.array([45.73086166, 91.46172332]), np.array([55.6374622042, 80.3196524031])],

        [populations[1], known_concentrations(lambda t: np.array([18., 36.])),
         np.array([64.02320633, 118.90024032]), np.array([67.9503762594, 87.9151129926])],

        [populations[2], known_concentrations(lambda t: np.array([18., 36.])),
         np.array([40.91708675, 91.46172332]), np.array([51.6749232285, 80.3196524031])],
    ])
def test_exposure_model_ndarray(data_registry, population, cm,
                                expected_exposure, expected_probability, cases_model):
    model = ExposureModel(data_registry, cm, ((),), population, cases_model)
    np.testing.assert_almost_equal(
        model.deposited_exposure(), expected_exposure
    )
    np.testing.assert_almost_equal(
        model.individual_infection_probability(), expected_probability, decimal=10
    )

    assert isinstance(model.individual_infection_probability(), np.ndarray)
    assert isinstance(model.expected_new_cases(), np.ndarray)
    assert model.individual_infection_probability().shape == (2,)
    assert model.expected_new_cases().shape == (2,)


@pytest.mark.parametrize("population, expected_deposited_exposure", [
        [populations[0], np.array([1.52436206, 1.52436206])],
        [populations[1], np.array([2.13410688, 1.98167067])],
        [populations[2], np.array([1.36390289, 1.52436206])],
    ])
def test_exposure_model_ndarray_and_float_mix(data_registry, population, expected_deposited_exposure, cases_model):
    func = lambda t: 0. if np.floor(t) % 2 else np.array([0.6, 0.6])

    # After merge_requests/539 normed_integrated_concentration computes normed_concentration_limit(t).
    # However, the expected_deposited_exposure values assume normed_integrated_concentration computes
    # normed_concentration_limit(_next_state_change(t)) = np.array([0.6, 0.6]) for all t
    func_lim = lambda t: func(24)
    cm = known_concentrations(func,func_lim)
    model = ExposureModel(data_registry, cm, ((),), population, cases_model)

    np.testing.assert_almost_equal(
        model.deposited_exposure(), expected_deposited_exposure
    )

    assert isinstance(model.individual_infection_probability(), np.ndarray)
    assert isinstance(model.expected_new_cases(), np.ndarray)


@pytest.mark.parametrize("population, expected_deposited_exposure", [
        [populations[0], np.array([1.52436206, 1.52436206])],
        [populations[1], np.array([2.13410688, 1.98167067])],
        [populations[2], np.array([1.36390289, 1.52436206])],
    ])
def test_exposure_model_vector(data_registry, population, expected_deposited_exposure, cases_model):
    cm_array = known_concentrations(lambda t: np.array([0.6, 0.6]))
    model_array = ExposureModel(data_registry, cm_array, ((),), population, cases_model)
    np.testing.assert_almost_equal(
        model_array.deposited_exposure(), np.array(expected_deposited_exposure)
    )


def test_exposure_model_scalar(data_registry, cases_model):
    cm_scalar = known_concentrations(lambda t: 0.6)
    model_scalar = ExposureModel(data_registry, cm_scalar, ((),), populations[0], cases_model)
    expected_deposited_exposure = 1.52436206
    np.testing.assert_almost_equal(
        model_scalar.deposited_exposure(), expected_deposited_exposure
    )

@pytest.fixture
def conc_model(data_registry):
    interesting_times = models.SpecificInterval(
        ([0., 1.], [1.01, 1.02], [12., 24.]),
    )
    always = models.SpecificInterval(((0., 24.), ))
    return models.ConcentrationModel(
        data_registry=data_registry,
        room=models.Room(25, models.PiecewiseConstant((0., 24.), (293,))),
        ventilation=models.AirChange(always, 5),
        infected_populations=(
            models.EmittingPopulation(
                data_registry=data_registry,
                number=1,
                presence=interesting_times,
                mask=models.Mask.types['No mask'],
                activity=models.Activity.types['Seated'],
                virus=models.Virus.types['SARS_CoV_2'],
                known_individual_emission_rate=970 * 50,
                # superspreading event, where ejection factor is fixed based
                # on Miller et al. (2020) - 50 represents the infectious dose.
                host_immunity=0.,
            ),
        ),
        evaporation_factor=0.3,
    )


@pytest.fixture
def diameter_dependent_model(conc_model, data_registry) -> models.ConcentrationModel:
    # Generate a diameter dependent model
    return replace(
        conc_model,
        infected_populations = (
            models.InfectedPopulation(
                data_registry=data_registry,
                number=1,
                presence=halftime,
                virus=models.Virus.types['SARS_CoV_2_DELTA'],
                mask=models.Mask.types['No mask'],
                activity=models.Activity.types['Seated'],
                expiration=expiration_distributions(data_registry)['Breathing'].build_model(SAMPLE_SIZE),
                host_immunity=0.,
            ),
        )
    )


@pytest.fixture
def cases_model():
    return ()


# Expected deposited exposure were computed with a trapezoidal integration, using
# a mesh of 10'000 pts per exposed presence interval.
@pytest.mark.parametrize(
    ["exposed_time_interval", "expected_deposited_exposure"],
    [
        [(0., 1.), 42.63222033436878],
        [(1., 1.01), 0.485377549596179],
        [(1.01, 1.02), 0.47058239520823814],
        [(12., 12.01), 0.01622776617499709],
        [(12., 24.), 595.1115223695439],
        [(0., 24.), 645.8401125684933],
    ]
)
def test_exposure_model_integral_accuracy(data_registry, exposed_time_interval,
                                          expected_deposited_exposure, conc_model, cases_model):
    presence_interval = models.SpecificInterval((exposed_time_interval,))
    population = models.Population(
        number=10, presence=presence_interval, activity=models.Activity.types['Standing'],
        mask=models.Mask.types['Type I'], host_immunity=0.,
    )
    model = ExposureModel(data_registry, conc_model, ((),), population, cases_model)
    np.testing.assert_allclose(model.deposited_exposure(), expected_deposited_exposure)


def test_infectious_dose_vectorization(cases_model, data_registry):
    infectious_doses=np.array([50, 20, 30])
    infected_population = models.InfectedPopulation(
        data_registry=data_registry,
        number=1,
        presence=halftime,
        mask=models.Mask.types['Type I'],
        activity=models.Activity.types['Standing'],
        virus=models.SARSCoV2(
            viral_load_in_sputum=1e9,
            infectious_dose=infectious_doses,
            viable_to_RNA_ratio = 0.5,
            transmissibility_factor=1.0,
        ),
        expiration=models.Expiration.types['Speaking'],
        host_immunity=0.,
    )
    cm = known_concentrations(lambda t: 0.6)
    cm = replace(cm, infected_populations=(infected_population,))
    cm = replace(cm, n_samples=len(infectious_doses))

    presence_interval = models.SpecificInterval(((0., 1.),))
    population = models.Population(
        number=10, presence=presence_interval, activity=models.Activity.types['Standing'],
        mask=models.Mask.types['Type I'], host_immunity=0.,
    )
    model = ExposureModel(data_registry, cm, ((),), population, cases_model)
    inf_probability = model.individual_infection_probability()
    assert isinstance(inf_probability, np.ndarray)
    assert inf_probability.shape == (3, )


@pytest.mark.parametrize(
    "pop, cases, infectiousness_days, AB, prob_random_individual", [
        [100_000, 68, 7, 5, 0.023800],
        [200_000, 121, np.array([7, 14]), 5, np.array([0.021175, 0.042350])],
        [np.array([100_000, 200_000]), 68, 14, 10, np.array([0.0952, 0.0476])],
        [150_000, np.array([68, 121]), 14, 2, np.array([0.012693, 0.022587])],
        [np.array([100_000, 200_000]), np.array([68, 121]), 7, 5, np.array([0.023450, 0.021175])]
    ]
)
def test_probability_random_individual(pop, cases, infectiousness_days, AB, prob_random_individual):
    cases = models.Cases(geographic_population=pop, geographic_cases=cases,
                        ascertainment_bias=AB)
    virus=models.SARSCoV2(
        viral_load_in_sputum=1e9,
        infectious_dose=50.,
        viable_to_RNA_ratio = 0.5,
        transmissibility_factor=1,
        infectiousness_days=infectiousness_days,
    )
    np.testing.assert_allclose(
        cases.probability_random_individual(virus), prob_random_individual, rtol=0.05
    )


@pytest.mark.parametrize(
    "pop, cases, AB, exposed, infected, prob_meet_infected_person", [
        [100000, 68, 5, 10, 1, 0.321509274],
        [100000, 121, 5, 20, 1, 0.302950694],
        [100000, np.array([68, 121]), 5, np.array([10, 20]), 1, np.array([0.321509274, 0.302950694])],
    ]
)
def test_prob_meet_infected_person(pop, cases, AB, exposed, infected, prob_meet_infected_person):
    cases = models.Cases(geographic_population=pop, geographic_cases=cases,
                        ascertainment_bias=AB)
    virus = models.Virus.types['SARS_CoV_2']
    np.testing.assert_allclose(cases.probability_meet_infected_person(virus, infected, exposed+infected),
                            prob_meet_infected_person, rtol=0.05)


@pytest.mark.parametrize(
    "exposed_population, cm, pop, cases, AB, probabilistic_exposure_probability",[
        [10, known_concentrations(lambda t: 18.),
        100000, 68, 5, 41.50971131],
        [10, known_concentrations(lambda t: 0.1),
        100000, 68, 5, 2.185785075],
        [20, known_concentrations(lambda t: 36.),
        100000, 68, 5, 64.09068488],
        [30, known_concentrations(lambda t: 0.6),
        100000, 68, 5, 55.93154502],
    ])
def test_probabilistic_exposure_probability(data_registry, exposed_population, cm,
        pop, AB, cases, probabilistic_exposure_probability):

    population = models.Population(
        number=exposed_population, 
        presence=models.PeriodicInterval(120, 60), 
        activity=models.Activity.types['Standing'],
        mask=models.Mask.types['Type I'], 
        host_immunity=0.,
        )
    model = ExposureModel(data_registry, cm, ((),), population, models.Cases(geographic_population=pop,
        geographic_cases=cases, ascertainment_bias=AB),)
    np.testing.assert_allclose(
        model.total_probability_rule(), probabilistic_exposure_probability, rtol=0.05
    )


@pytest.mark.parametrize(
    "volume, outside_temp, window_height, opening_length", [
        [np.array([50, 100]), models.PiecewiseConstant((0., 24.), (293.,)), 1., 1.,], # Verify (room) volume vectorization.
        [50, models.PiecewiseConstant((0., 12, 24.),
            (np.array([293., 300.]), np.array([305., 310.]),)), 1., 1.,], # Verify (ventilation) outside_temp vectorization.
        [50, models.PiecewiseConstant((0., 24.), (293.,)),
            np.array([1., 0.5]), 1.], # Verify (ventilation) window_height vectorization.
        [50, models.PiecewiseConstant((0., 24.), (293.,)),
            1., np.array([1., 0.5])], # Verify (ventilation) opening_length vectorization.
    ]
)
def test_diameter_vectorization_window_opening(data_registry, diameter_dependent_model, volume, outside_temp,
                                                window_height, opening_length, cases_model, error_msg_MC_sampled_diameter_and_removal):
    with pytest.raises(ValueError, match=error_msg_MC_sampled_diameter_and_removal):
        models.ExposureModel(
            data_registry, 
            concentration_model=replace(diameter_dependent_model,
                room = models.Room(volume=volume, inside_temp=models.PiecewiseConstant((0., 24.), (293.,)), humidity=0.3),
                ventilation=models.SlidingWindow(
                    data_registry=data_registry,
                    active=models.PeriodicInterval(period=120, duration=120),
                    outside_temp=outside_temp,
                    window_height=window_height,
                    opening_length=opening_length
                ),
            ), 
            exposed=populations[0], 
            geographical_data=cases_model,
            short_range=((),),
        )


def test_diameter_vectorization_hinged_window(data_registry, diameter_dependent_model, cases_model, error_msg_MC_sampled_diameter_and_removal):
    # Verify (ventilation) window_width vectorization.
    with pytest.raises(ValueError, match=error_msg_MC_sampled_diameter_and_removal):
                models.ExposureModel(
            data_registry, 
            concentration_model=replace(diameter_dependent_model,
                ventilation = models.HingedWindow(
                    active=models.PeriodicInterval(period=120, duration=120),
                    outside_temp=models.PiecewiseConstant((0., 24.), (293.,)),
                    window_height=1.,
                    opening_length=1.,
                    window_width=np.array([1., 0.5])
                )
            ),
            exposed=populations[0], 
            geographical_data=cases_model,
            short_range=((),),
        )


def test_diameter_vectorization_HEPA_filter(data_registry, diameter_dependent_model, cases_model, error_msg_MC_sampled_diameter_and_removal):
    # Verify (ventilation) q_air_mech vectorization.
    with pytest.raises(ValueError, match=error_msg_MC_sampled_diameter_and_removal):
        models.ExposureModel(
            data_registry=data_registry, 
            concentration_model=replace(diameter_dependent_model,
                ventilation = models.HEPAFilter(
                    active=models.PeriodicInterval(period=120, duration=120),
                    q_air_mech=np.array([0.5, 1.])
                )
            ), 
            exposed=populations[1], 
            geographical_data=cases_model,
            short_range=((),),
        )


def test_diameter_vectorization_air_change(data_registry, diameter_dependent_model, cases_model, error_msg_MC_sampled_diameter_and_removal):
    # Verify (ventilation) air_exch vectorization.
    with pytest.raises(ValueError, match=error_msg_MC_sampled_diameter_and_removal):
        models.ExposureModel(
            data_registry=data_registry, 
            concentration_model=replace(diameter_dependent_model,
                ventilation = models.AirChange(
                    active=models.PeriodicInterval(period=120, duration=120),
                    air_exch=np.array([0.5, 1.])
                )
            ), 
            exposed=populations[2], 
            geographical_data=cases_model,
            short_range=((),),
        )


@pytest.mark.parametrize(
    "volume, inside_temp, humidity", [
        [np.array([50, 100]), models.PiecewiseConstant((0., 24.), (293.,)), 0.3], # Verify room volume vectorization
        [50, models.PiecewiseConstant((0., 12, 24.), (np.array([293., 300.]), np.array([305., 310.]))), 0.3], # Verify room inside_temp vectorization
        [50, models.PiecewiseConstant((0., 24.), (293.,)), np.array([0.3, 0.5])], # Verify room humidity vectorization
    ]
)
def test_diameter_vectorization_room(data_registry, diameter_dependent_model, cases_model, volume, inside_temp, humidity, error_msg_MC_sampled_diameter_and_removal):
    with pytest.raises(ValueError, match=error_msg_MC_sampled_diameter_and_removal):
        models.ExposureModel(
            data_registry=data_registry, 
            concentration_model=replace(diameter_dependent_model,
                room = models.Room(volume=volume, inside_temp=inside_temp, humidity=humidity),
                ventilation = models.HVACMechanical(active=models.SpecificInterval(((0., 24.), )), q_air_mech=100.)
            ), 
        exposed=populations[0], 
        geographical_data=cases_model,
        short_range=((),),
    )


@pytest.mark.parametrize(
    ["cm", "host_immunity", "expected_probability"],
    [
        [known_concentrations(lambda t: 18.), np.array([0.25, 0.5]), np.array([57.40415859, 41.03956914])],
        [known_concentrations(lambda t: 18.), np.array([0., 1.]), np.array([67.95037626, 0.])],
    ]
)
def test_host_immunity_vectorization(data_registry, cases_model, cm, host_immunity, expected_probability):
    population = models.Population(
        number=10, 
        presence=halftime, 
        activity=models.Activity.types['Standing'],
        mask=models.Mask(np.array([0.3, 0.35])), 
        host_immunity=host_immunity,
    )
    model = ExposureModel(data_registry, cm, ((),), population, cases_model)
    inf_probability = model.individual_infection_probability()

    np.testing.assert_almost_equal(
        inf_probability, expected_probability, decimal=1
    )
    assert isinstance(inf_probability, np.ndarray)
    assert inf_probability.shape == (2, )

def test_invalid_short_range(data_registry, conc_model, cases_model):
    model = ExposureModel(data_registry, conc_model, ((),), populations[0], cases_model)
    with pytest.raises(ValueError, match="'short_range' must contain exactly one tuple of short-range interactions "
            "for each infected population. Got 1 infected populations and " \
            "2 tuples of short-range interactions."):
        nested_replace(model, {'short_range': ((),())})
    with pytest.raises(ValueError, match="'short_range' must contain exactly one tuple of short-range interactions "
            "for each infected population. Got 1 infected populations and " \
            "0 tuples of short-range interactions."):
        nested_replace(model, {'short_range': ()})
