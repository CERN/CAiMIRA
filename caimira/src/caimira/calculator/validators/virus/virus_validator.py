import dataclasses
import datetime
import logging
import typing
import re
import json

from collections import defaultdict
import numpy as np

from caimira import __version__ as calculator_version
from ..form_validator import FormData, cast_class_fields, time_string_to_minutes
from ..defaults import (DEFAULTS, CONFIDENCE_LEVEL_OPTIONS,
                        MECHANICAL_VENTILATION_TYPES, MASK_WEARING_OPTIONS, MONTH_NAMES, VACCINE_BOOSTER_TYPE, VACCINE_TYPE,
                        VENTILATION_TYPES, VOLUME_TYPES, WINDOWS_OPENING_REGIMES, WINDOWS_TYPES)
from ...models import models, data, dataclass_utils, monte_carlo as mc
from ...models.monte_carlo.data import activity_distributions, virus_distributions, mask_distributions, short_range_distances
from ...models.monte_carlo.data import expiration_distribution, expiration_BLO_factors, expiration_distributions

LOG = logging.getLogger("MODEL")

minutes_since_midnight = typing.NewType('minutes_since_midnight', int)


@dataclasses.dataclass
class VirusFormData(FormData):
    ascertainment_bias: str
    activity_type: str
    air_changes: float
    air_supply: float
    arve_sensors_option: bool
    calculator_version: str
    ceiling_height: float
    CO2_fitting_result: dict
    conditional_probability_viral_loads: bool
    event_month: str
    exposure_option: str
    floor_area: float
    geographic_cases: int
    geographic_population: int
    hepa_amount: float
    hepa_option: bool
    humidity: str
    inside_temp: float
    location_latitude: float
    location_longitude: float
    location_name: str
    mask_type: str
    mask_wearing_option: str
    mechanical_ventilation_type: str
    opening_distance: float
    custom_activity: dict
    room_heating_option: bool
    room_number: str
    sensor_in_use: str
    short_range_interactions: list
    short_range_occupants: int
    short_range_option: str
    simulation_name: str
    vaccine_booster_option: bool
    vaccine_booster_type: str
    vaccine_option: bool
    vaccine_type: str
    ventilation_type: str
    virus_type: str
    volume_type: str
    window_height: float
    window_opening_regime: str
    window_type: str
    window_width: float
    windows_duration: float
    windows_frequency: float
    windows_number: int

    _DEFAULTS: typing.ClassVar[typing.Dict[str, typing.Any]] = DEFAULTS

    def validate(self):
        # Validate population parameters
        self.validate_population_parameters()

        validation_tuples = [('activity_type', self.data_registry.population_scenario_activity.keys()),
                             ('ascertainment_bias', CONFIDENCE_LEVEL_OPTIONS),
                             ('event_month', MONTH_NAMES),
                             ('mechanical_ventilation_type', MECHANICAL_VENTILATION_TYPES),
                             ('mask_type', list(mask_distributions(self.data_registry).keys())),
                             ('mask_wearing_option', MASK_WEARING_OPTIONS),
                             ('vaccine_type', VACCINE_TYPE),
                             ('vaccine_booster_type', VACCINE_BOOSTER_TYPE),
                             ('ventilation_type', VENTILATION_TYPES),
                             ('virus_type', list(virus_distributions(self.data_registry).keys())),
                             ('volume_type', VOLUME_TYPES),
                             ('window_opening_regime', WINDOWS_OPENING_REGIMES),
                             ('window_type', WINDOWS_TYPES)]

        for attr_name, valid_set in validation_tuples:
            if getattr(self, attr_name) not in valid_set:
                raise ValueError(
                    f"{getattr(self, attr_name)} is not a valid value for {attr_name}")

        # Validate number of infected people == 1 when activity is Conference/Training.
        if self.activity_type == 'training' and self.infected_people > 1:
            raise ValueError(
                'Conference/Training activities are limited to 1 infected.')

        # Validate ventilation parameters
        if self.ventilation_type == 'natural_ventilation':
            if self.window_type == 'not-applicable':
                raise ValueError(
                    "window_type cannot be 'not-applicable' if "
                    "ventilation_type is 'natural_ventilation'"
                )
            if self.window_opening_regime == 'not-applicable':
                raise ValueError(
                    "window_opening_regime cannot be 'not-applicable' if "
                    "ventilation_type is 'natural_ventilation'"
                )
            if (self.window_opening_regime == 'windows_open_periodically' and
                    self.windows_duration > self.windows_frequency):
                raise ValueError(
                    'Duration cannot be bigger than frequency.'
                )

        if (self.ventilation_type == 'mechanical_ventilation'
                and self.mechanical_ventilation_type == 'not-applicable'):
            raise ValueError("mechanical_ventilation_type cannot be 'not-applicable' if "
                             "ventilation_type is 'mechanical_ventilation'")

        # Validate specific inputs - breaks (exposed and infected)
        if self.specific_breaks != {}:
            if type(self.specific_breaks) is not dict:
                raise TypeError(
                    'The specific breaks should be in a dictionary.')

            dict_keys = list(self.specific_breaks.keys())
            if "exposed_breaks" not in dict_keys:
                raise TypeError(
                    f'Unable to fetch "exposed_breaks" key. Got "{dict_keys[0]}".')
            if "infected_breaks" not in dict_keys:
                raise TypeError(
                    f'Unable to fetch "infected_breaks" key. Got "{dict_keys[1]}".')

            for population_breaks in ['exposed_breaks', 'infected_breaks']:
                if self.specific_breaks[population_breaks] != []:
                    if type(self.specific_breaks[population_breaks]) is not list:
                        raise TypeError(
                            f'All breaks should be in a list. Got {type(self.specific_breaks[population_breaks])}.')
                    for input_break in self.specific_breaks[population_breaks]:
                        # Input validations.
                        if type(input_break) is not dict:
                            raise TypeError(
                                f'Each break should be a dictionary. Got {type(input_break)}.')
                        dict_keys = list(input_break.keys())
                        if "start_time" not in input_break:
                            raise TypeError(
                                f'Unable to fetch "start_time" key. Got "{dict_keys[0]}".')
                        if "finish_time" not in input_break:
                            raise TypeError(
                                f'Unable to fetch "finish_time" key. Got "{dict_keys[1]}".')
                        for time in input_break.values():
                            if not re.compile("^(2[0-3]|[01]?[0-9]):([0-5]?[0-9])$").match(time):
                                raise TypeError(
                                    f'Wrong time format - "HH:MM". Got "{time}".')

        if not self.occupancy:
            self.validate_custom_activity()

        # Validate number of people with short-range interactions
        if not self.occupancy:
            # Legacy usage - occupancy input is not defined (default empty dict)
            max_occupants_for_sr = self.total_people - self.infected_people
        else:
            max_occupants_for_sr = 0
            for group in self.occupancy['groups']:
                exposed_occupants_in_group = group['total_people'] - group['infected']
                max_occupants_for_sr = max(max_occupants_for_sr, exposed_occupants_in_group)
                
        if self.short_range_occupants > max_occupants_for_sr:
            raise ValueError(
                f'The total number of occupants having short-range interactions ({self.short_range_occupants}) should be lower than the exposed population ({max_occupants_for_sr}).'
            )

        # Validate short-range interactions interval
        if self.short_range_option == "short_range_yes":
            if isinstance(self.short_range_interactions, dict):
                # Checks if short_range_interactions input is not empty
                if len(self.short_range_interactions) == 0:
                    raise ValueError(f'When short_range_option input is set to "{self.short_range_option}", the short_range_interactions input should not be empty. Got {self.short_range_interactions}.')
                # Checks that the number of groups in the short_range_interactions input is less or equal than those defined in the occupancy
                elif not self.occupancy:
                    # Legacy usage - occupancy input is not defined (default empty dict)
                    if len(self.short_range_interactions) > 1:
                        raise ValueError(f'Incompatible number of occupancy groups in the short_range_interactions input. Got {len(self.short_range_interactions)} groups when the maximum is 1.')
                else:
                    if len(self.short_range_interactions) > len(self.occupancy):
                        raise ValueError(f'Incompatible number of occupancy groups in the short_range_interactions input. Got {len(self.short_range_interactions)} groups when the maximum is {len(self.occupancy)} (from the occupancy input).')
                for group_id, interactions in self.short_range_interactions.items():
                    self.validate_short_range_interaction_input(group_id, interactions)

    def validate_custom_activity(self, dynamic_group: typing.Optional[dict] = None):
        if self.occupancy and dynamic_group:
            custom_activity = dynamic_group['custom_activity']
        else:
            custom_activity = self.custom_activity
        
        if custom_activity != {}:
            if type(custom_activity) is not dict:
                raise TypeError(
                    'The custom activities should be in a dictionary.')

            dict_keys = list(custom_activity.keys())
            if "physical_activity" not in dict_keys:
                raise TypeError(
                    f'Unable to fetch "physical_activity" key. Got "{dict_keys[0]}".')
            if "respiratory_activity" not in dict_keys:
                raise TypeError(
                    f'Unable to fetch "respiratory_activity" key. Got "{dict_keys[1]}".')

            if type(custom_activity['physical_activity']) is not str:
                raise TypeError(
                    'The physical activities should be a single string.')

            if type(custom_activity['respiratory_activity']) is not list:
                raise TypeError(
                    'The respiratory activities should be in a list.')

            total_percentage = 0
            for respiratory_activity in custom_activity['respiratory_activity']:
                if type(respiratory_activity) is not dict:
                    raise TypeError(
                        'Each respiratory activity should be defined in a dictionary.')
                dict_keys = list(respiratory_activity.keys())
                if "type" not in dict_keys:
                    raise TypeError(
                        f'Unable to fetch "type" key. Got "{dict_keys[0]}".')
                if "percentage" not in dict_keys:
                    raise TypeError(
                        f'Unable to fetch "percentage" key. Got "{dict_keys[1]}".')
                total_percentage += respiratory_activity['percentage']

            if total_percentage != 100:
                raise ValueError(
                    f'The sum of all respiratory activities should be 100. Got {total_percentage}.')
    
    def initialize_room(self) -> models.Room:
        # Initializes room with volume either given directly or as product of area and height
        if self.volume_type == 'room_volume_explicit':
            volume = self.room_volume
        else:
            volume = self.floor_area * self.ceiling_height

        if self.arve_sensors_option == False:
            if self.room_heating_option:
                humidity = self.data_registry.room['humidity_with_heating']
            else:
                humidity = self.data_registry.room['humidity_without_heating']
            inside_temp = self.data_registry.room['inside_temp']
        else:
            humidity = float(self.humidity)
            inside_temp = self.inside_temp

        return models.Room(volume=volume, inside_temp=models.PiecewiseConstant((0, 24), (inside_temp,)), humidity=humidity) # type: ignore

    def build_model(self, sample_size: typing.Optional[int] = None) -> models.ExposureModelGroup:
        sample_size = sample_size or self.data_registry.monte_carlo['sample_size']
        room: models.Room = self.initialize_room()
        ventilation: models._VentilationBase = self.ventilation()

        if not self.occupancy:
            geographical_data: models.Cases = mc.Cases(
                geographic_population=self.geographic_population,
                geographic_cases=self.geographic_cases,
                ascertainment_bias=CONFIDENCE_LEVEL_OPTIONS[self.ascertainment_bias],
            )
            virus = virus_distributions(self.data_registry)[self.virus_type]
            infected_population: models.InfectedPopulation = self.infected_population(virus)
            short_range = defaultdict(list)

            # If not occupancy, there is only one population which has all the interactions
            # so we do not check the (assumed redundant) populations labels
            if self.short_range_option == "short_range_yes":
                sr_models: typing.Tuple[typing.Tuple[models.ShortRangeModel, ...], ...] = tuple(
                    tuple(
                        self._build_short_range_model(interaction)
                        for interaction in self.short_range_interactions
                    ),
                )
            else:
                sr_models = ((),)
                
            # Legacy usage - occupancy input is not defined (default empty dict)
            exposed_population = self.exposed_population()
            short_range_tuple = tuple(item for sublist in short_range.values() for item in sublist)
            return mc.ExposureModelGroup(
                data_registry=self.data_registry,
                exposure_models = (mc.ExposureModel(
                    data_registry=self.data_registry,
                    concentration_model=mc.ConcentrationModel(
                        data_registry=self.data_registry,
                        room=room,
                        ventilation=ventilation,
                        infected_populations=(infected_population,),
                        evaporation_factor=0.3,
                    ),
                    exposed=exposed_population,
                    geographical_data=geographical_data,
                    exposed_to_short_range=self.short_range_occupants,
                    short_range=(short_range_tuple,),
                ),)
            ).build_model(sample_size)
        
        else:
            geographical_data = mc.Cases(
                geographic_population=self.occupancy['cases']['geographic_population'],
                geographic_cases=self.occupancy['cases']['geographic_cases'],
                ascertainment_bias=CONFIDENCE_LEVEL_OPTIONS[self.occupancy['cases']['ascertainment_bias']],
            )
            virus = virus_distributions(self.data_registry)[self.occupancy['virus_type']].build_model(sample_size)
            infected_populations = tuple([self.infected_population(virus, dynamic_group) for dynamic_group in self.occupancy["groups"] 
                                          if self.infected_population(virus, dynamic_group)])

            exposure_models = []
            for dynamic_group in self.occupancy["groups"]:
                exposed_population = self.exposed_population(dynamic_group)
                if not exposed_population:
                    continue

                if self.short_range_option == "short_range_yes":
                    sr_models: typing.Tuple[typing.Tuple[models.ShortRangeModel, ...], ...] = tuple(
                        tuple(
                            self._build_short_range_model(interaction)
                            for interaction in self.short_range_interactions
                            if interaction["infected_id"] == infected_population.identifier
                            and interaction["exposed_id"] == exposed_population.identifier
                        )
                        for infected_population in infected_populations
                    )
                else:
                    sr_models = ((),)*len(infected_populations)

                conc_model = mc.ConcentrationModel(
                    data_registry=self.data_registry,
                    room=room,
                    ventilation=ventilation,
                    infected_populations=infected_populations,
                    evaporation_factor=0.3,
                )
                
                n_exposed = dynamic_group['total_people'] - dynamic_group['infected'] # assume all exposed are in all short-range interactions of the group
                exposure_models.append(
                    mc.ExposureModel(
                        data_registry=self.data_registry,
                        concentration_model=conc_model,
                        exposed=exposed_population,
                        geographical_data=geographical_data,
                        exposed_to_short_range=n_exposed,
                        short_range=sr_models, 
                    ))
        

            return mc.ExposureModelGroup(
                data_registry=self.data_registry,
                exposure_models=tuple(exposure_models)
                ).build_model(sample_size)

    def _build_short_range_model(self, interaction) -> mc.ShortRangeModel:
        activity_type = interaction['activity_type']
        activity_defn = self.data_registry.population_scenario_activity[activity_type]['activity']
        expiration_defn = self.data_registry.population_scenario_activity[activity_type]['expiration']
        if (activity_type == 'smallmeeting'):
            # Conversation of N people is approximately 1/N% of the time speaking.
            total_people: int = max(infected_occupancy.values) # type: ignore
            expiration_defn = {'Speaking': 1, 'Breathing': total_people - 1}
        elif (activity_type == 'custom'):
            activity_defn, expiration_defn = self.generate_custom_activity_expiration(interaction)

        activity = activity_distributions(self.data_registry)[activity_defn]
        expiration = build_expiration(self.data_registry, expiration_defn, short_range=True)

        return mc.ShortRangeModel(
            data_registry=self.data_registry,
            activity=activity,
            expiration=expiration,
            presence=self.short_range_interval(interaction),
            distance=short_range_distances(self.data_registry),
        )

    def build_CO2_model(self, sample_size: typing.Optional[int] = None) -> models.CO2ConcentrationModel:
        """
        Builds a CO2 model that considers the type of
        activity and data from the defined population groups.
        """
        sample_size = sample_size or self.data_registry.monte_carlo['sample_size']

        if (self.activity_type == 'custom'):
            activity_defn, _ = self.generate_custom_activity_expiration()
        else:
            activity_defn = self.data_registry.population_scenario_activity[
                self.activity_type]['activity']
        
        occupancy = self.build_CO2_piecewise()
        population = mc.SimplePopulation(
            number=occupancy,
            presence=None,
            activity=activity_distributions(self.data_registry)[activity_defn],
        )

        # Builds a CO2 concentration model based on model inputs
        return mc.CO2ConcentrationModel(
            data_registry=self.data_registry,
            room=self.initialize_room(),
            ventilation=self.ventilation(),
            CO2_emitting_populations=(population,),
        ).build_model(size=sample_size)

    def tz_name_and_utc_offset(self) -> typing.Tuple[str, float]:
        """
        Return the timezone name (e.g. CET), and offset, in hours, that need to
        be *added* to UTC to convert to the form location's timezone.

        """
        month = MONTH_NAMES.index(self.event_month) + 1
        timezone = data.weather.timezone_at(
            latitude=self.location_latitude, longitude=self.location_longitude,
        )
        # We choose the first of the month for the current year.
        date = datetime.datetime(datetime.datetime.now().year, month, 1)
        name = timezone.tzname(date)
        assert isinstance(name, str)
        utc_offset_td = timezone.utcoffset(date)
        assert isinstance(utc_offset_td, datetime.timedelta)
        utc_offset_hours = utc_offset_td.total_seconds() / 60 / 60
        return name, utc_offset_hours

    def outside_temp(self) -> models.PiecewiseConstant:
        """
        Return the outside temperature as a PiecewiseConstant in the destination
        timezone.

        """
        month = MONTH_NAMES.index(self.event_month) + 1

        wx_station = self.nearest_weather_station()
        temp_profile = data.weather.mean_hourly_temperatures(
            wx_station=wx_station[0], month=MONTH_NAMES.index(self.event_month) + 1)

        _, utc_offset = self.tz_name_and_utc_offset()

        # Offset the source times according to the difference from UTC (as a
        # result the first data value may no longer be a midnight, and the hours
        # no longer ordered modulo 24).
        source_times = np.arange(24) + utc_offset
        times, temp_profile = data.weather.refine_hourly_data(
            source_times,
            temp_profile,
            npts=24*10,  # 10 steps per hour => 6 min steps
        )
        outside_temp = models.PiecewiseConstant(
            tuple(float(t) for t in times), tuple(float(t)
                                                  for t in temp_profile),
        )
        return outside_temp

    def ventilation(self) -> models._VentilationBase:
        always_on = models.PeriodicInterval(period=120, duration=120)
        periodic_interval = models.PeriodicInterval(self.windows_frequency, self.windows_duration,
                                                    min(self.infected_start, self.exposed_start)/60)
        if self.ventilation_type == 'from_fitting':
            ventilations = []
            transition_times = self.CO2_fitting_result['transition_times']
            for index, (start, stop) in enumerate(zip(transition_times[:-1], transition_times[1:])):
                ventilations.append(models.AirChange(active=models.SpecificInterval(present_times=((start, stop), )),
                                                     air_exch=self.CO2_fitting_result['ventilation_values'][index]))
            return models.MultipleVentilation(tuple(ventilations))

        # Initializes a ventilation instance as a window if 'natural_ventilation' is selected, or as a HEPA-filter otherwise
        if self.ventilation_type == 'natural_ventilation':
            if self.window_opening_regime == 'windows_open_periodically':
                window_interval = periodic_interval
            else:
                window_interval = always_on

            outside_temp = self.outside_temp()

            ventilation: models.Ventilation
            if self.window_type == 'window_sliding':
                ventilation = models.SlidingWindow(
                    data_registry=self.data_registry,
                    active=window_interval,
                    outside_temp=outside_temp,
                    window_height=self.window_height,
                    opening_length=self.opening_distance,
                    number_of_windows=self.windows_number,
                )
            elif self.window_type == 'window_hinged':
                ventilation = models.HingedWindow(
                    active=window_interval,
                    outside_temp=outside_temp,
                    window_height=self.window_height,
                    window_width=self.window_width,
                    opening_length=self.opening_distance,
                    number_of_windows=self.windows_number,
                )

        elif self.ventilation_type == "no_ventilation":
            ventilation = models.AirChange(active=always_on, air_exch=0.)
        else:
            if self.mechanical_ventilation_type == 'mech_type_air_changes':
                ventilation = models.AirChange(
                    active=always_on, air_exch=self.air_changes)
            else:
                ventilation = models.HVACMechanical(
                    active=always_on, q_air_mech=self.air_supply)

        # This is a minimal, always present source of ventilation, due
        # to the air infiltration from the outside.
        # See CERN-OPEN-2021-004, p. 12.
        # type: ignore
        residual_vent: float = self.data_registry.ventilation['infiltration_ventilation'] # type: ignore
        infiltration_ventilation = models.AirChange(
            active=always_on, air_exch=residual_vent)
        if self.hepa_option:
            hepa = models.HEPAFilter(
                active=always_on, q_air_mech=self.hepa_amount)
            return models.MultipleVentilation((ventilation, hepa, infiltration_ventilation))
        else:
            return models.MultipleVentilation((ventilation, infiltration_ventilation))

    def nearest_weather_station(self) -> data.weather.WxStationRecordType:
        """Return the nearest weather station (which has valid data) for this form"""
        return data.weather.nearest_wx_station(
            longitude=self.location_longitude, latitude=self.location_latitude
        )

    def mask(self) -> models.Mask:
        # Initializes the mask type if mask wearing is "continuous", otherwise instantiates the mask attribute as
        # the "No mask"-mask
        if self.mask_wearing_option == 'mask_on':
            mask = mask_distributions(self.data_registry)[self.mask_type]
        else:
            mask = models.Mask.types['No mask']
        return mask

    def generate_custom_activity_expiration(self, activity_dict: typing.Optional[dict] = None) -> typing.Tuple[typing.Any, ...]:
        # It means the custom activity is not defined by a specific input.
        if not self.occupancy and not activity_dict:
            respiratory_dict = {}
            for respiratory_activity in self.custom_activity['respiratory_activity']:
                respiratory_dict[respiratory_activity['type']] = respiratory_activity['percentage']
            return (self.custom_activity['physical_activity'], respiratory_dict)
        else:
            respiratory_dict = {}
            for respiratory_activity in activity_dict['custom_activity']['respiratory_activity']:
                respiratory_dict[respiratory_activity['type']] = respiratory_activity['percentage']
            return (activity_dict['custom_activity']['physical_activity'], respiratory_dict)

    def infected_population(self, virus, dynamic_group: typing.Optional[dict] = None) -> mc.InfectedPopulation:
        """
        Generates an InfectedPopulation class, for both static and
        dynamic occupancy.
        """
        if not dynamic_group and not self.occupancy:
            # Legacy usage - occupancy input is not defined (default empty dict)
            infected_occupancy: typing.Union[int, models.IntPiecewiseConstant] = self.infected_people
            infected_presence = self.infected_present_interval()

            # Activity and expiration
            activity_defn = self.data_registry.population_scenario_activity[
                self.activity_type]['activity']
            expiration_defn = self.data_registry.population_scenario_activity[
                self.activity_type]['expiration']
            if (self.activity_type == 'smallmeeting'):
                # Conversation of N people is approximately 1/N% of the time speaking.
                total_people: int = self.total_people # type: ignore
                expiration_defn = {'Speaking': 1, 'Breathing': total_people - 1}
            elif (self.activity_type == 'custom'):
                activity_defn, expiration_defn = self.generate_custom_activity_expiration()

            activity = activity_distributions(self.data_registry)[activity_defn]
            expiration = build_expiration(self.data_registry, expiration_defn)

            return mc.InfectedPopulation(
                data_registry=self.data_registry,
                number=infected_occupancy,
                presence=infected_presence,
                virus=virus,
                mask=self.mask(),
                activity=activity,
                expiration=expiration,
                # Vaccination status does not affect the infected population (for the time being)
                host_immunity=0.,
            )
        else:
            # Occupancy
            infected_occupancy = dynamic_group['infected']
            if infected_occupancy == 0:
                return False
            infected_presence = None

            infected_presence = models.SpecificInterval(
                present_times=tuple((time_string_to_minutes(interval['start_time']) / 60, time_string_to_minutes(interval['finish_time']) / 60) 
                                    for interval in dynamic_group["presence"])
            )

            # Activity and expiration
            activity_type = dynamic_group['activity_type']
            activity_defn = self.data_registry.population_scenario_activity[activity_type]['activity']
            expiration_defn = self.data_registry.population_scenario_activity[activity_type]['expiration']
            if (activity_type == 'smallmeeting'):
                # Conversation of N people is approximately 1/N% of the time speaking.
                total_people: int = max(infected_occupancy.values) # type: ignore
                expiration_defn = {'Speaking': 1, 'Breathing': total_people - 1}
            elif (activity_type == 'custom'):
                activity_defn, expiration_defn = self.generate_custom_activity_expiration(dynamic_group)

            activity = activity_distributions(self.data_registry)[activity_defn]
            expiration = build_expiration(self.data_registry, expiration_defn)

            # Mask
            if dynamic_group['mask_wearing_option'] == 'mask_on':
                mask = mask_distributions(self.data_registry)[dynamic_group['mask_type']]
            else:
                mask = models.Mask.types['No mask']

            return mc.InfectedPopulation(
                data_registry=self.data_registry,
                identifier=dynamic_group['identifier'],
                number=infected_occupancy,
                presence=infected_presence,
                virus=virus,
                mask=mask,
                activity=activity,
                expiration=expiration,
                # Vaccination status does not affect the infected population (for the time being)
                host_immunity=0.,
            )

    def exposed_population(self, dynamic_group: typing.Optional[dict] = None) -> mc.Population:
        """
        Generates an exposed Population class, for both static and
        dynamic occupancy. The number of people is constant for a
        single group of exposed population, except when breaks are defined.
        """
        if not dynamic_group and not self.occupancy:
            # The number of exposed occupants is the total number of occupants
            # minus the number of infected occupants.
            exposed_occupancy = self.total_people - self.infected_people
            if exposed_occupancy == 0:
                return False
            exposed_presence = self.exposed_present_interval()

            # Activity
            activity_defn = (self.custom_activity['physical_activity']
                            if self.activity_type == 'custom'
                            else str(self.data_registry.population_scenario_activity[self.activity_type]['activity']))
            activity = activity_distributions(self.data_registry)[activity_defn]

            # Vaccination
            if self.vaccine_option:
                host_immunity: float = data.vaccine_primary_host_immunity[self.vaccine_type] # type: ignore
                # if booster
                if (self.vaccine_booster_option and self.vaccine_booster_type != 'Other'):
                    for vaccine in data.vaccine_booster_host_immunity:
                        if (vaccine['primary series vaccine'] == self.vaccine_type and
                            vaccine['booster vaccine'] == self.vaccine_booster_type):
                            host_immunity = vaccine['VE'] # type: ignore
                            break
            else:
                host_immunity = 0.
    
            return mc.Population(
                identifier="group_1",
                number=exposed_occupancy,
                presence=exposed_presence,
                activity=activity,
                mask=self.mask(),
                host_immunity=host_immunity,
            )
        
        else:
            exposed_occupancy = dynamic_group['total_people'] - dynamic_group['infected']
            if exposed_occupancy == 0:
                return False
            exposed_presence = models.SpecificInterval(
                present_times=tuple((time_string_to_minutes(interval['start_time']) / 60, time_string_to_minutes(interval['finish_time']) / 60) 
                                    for interval in dynamic_group["presence"])
            )

            # Activity
            activity_defn = (dynamic_group['custom_activity']['physical_activity']
                                if dynamic_group['activity_type'] == 'custom'
                                else str(self.data_registry.population_scenario_activity[dynamic_group['activity_type']]['activity']))
            activity = activity_distributions(self.data_registry)[activity_defn]

            # Vaccination
            if bool(int(dynamic_group['vaccine_option'])):
                host_immunity = data.vaccine_primary_host_immunity[dynamic_group['vaccine_type']] # type: ignore
                # if booster
                if (bool(int(dynamic_group['vaccine_booster_option'])) and dynamic_group['vaccine_booster_type'] != 'Other'):
                    for vaccine in data.vaccine_booster_host_immunity:
                        if (vaccine['primary series vaccine'] == dynamic_group['vaccine_type'] and
                            vaccine['booster vaccine'] == dynamic_group['vaccine_booster_type']):
                            host_immunity = vaccine['VE'] # type: ignore
                            break
            else:
                host_immunity = 0.

            # Mask
            if dynamic_group['mask_wearing_option'] == 'mask_on':
                mask = mask_distributions(self.data_registry)[dynamic_group['mask_type']]
            else:
                mask = models.Mask.types['No mask']

            return mc.Population(
                identifier=dynamic_group['identifier'],
                number=exposed_occupancy,
                presence=exposed_presence,
                activity=activity,
                mask=mask,
                host_immunity=host_immunity,
            )

    def short_range_interval(self, interaction) -> models.SpecificInterval:
        start_time = time_string_to_minutes(interaction['start_time'])
        duration = float(interaction['duration'])
        return models.SpecificInterval(present_times=((start_time/60, (start_time + duration)/60),))


def build_expiration(data_registry, expiration_definition, short_range=False) -> mc._ExpirationBase:
    if isinstance(expiration_definition, str):
        if short_range:
            return expiration_distributions(data_registry, short_range=True)[expiration_definition]
        return expiration_distributions(data_registry)[expiration_definition]
    elif isinstance(expiration_definition, dict):
        total_weight = sum(expiration_definition.values())
        BLO_factors = np.sum([
            np.array(expiration_BLO_factors(data_registry)
                     [exp_type]) * weight/total_weight
            for exp_type, weight in expiration_definition.items()
        ], axis=0)
        return expiration_distribution(data_registry=data_registry, BLO_factors=tuple(BLO_factors), short_range=short_range)

def baseline_raw_form_data() -> typing.Dict[str, typing.Union[str, float]]:
    # Note: This isn't a special "baseline". It can be updated as required.
    return {
        'activity_type': 'office',
        'air_changes': '',
        'air_supply': '',
        'ascertainment_bias': 'confidence_low',
        'calculator_version': calculator_version,
        'ceiling_height': '',
        'conditional_probability_viral_loads': '0',
        'event_month': 'January',
        'exposed_coffee_break_option': 'coffee_break_4',
        'exposed_coffee_duration': '10',
        'exposed_finish': '18:00',
        'exposed_lunch_finish': '13:30',
        'exposed_lunch_option': '1',
        'exposed_lunch_start': '12:30',
        'exposed_start': '09:00',
        'floor_area': '',
        'geographic_cases': 0,
        'geographic_population': 0,
        'hepa_amount': '250',
        'hepa_option': '0',
        'humidity': '0.5',
        'infected_coffee_break_option': 'coffee_break_4',
        'infected_coffee_duration': '10',
        'infected_dont_have_breaks_with_exposed': '1',
        'infected_finish': '18:00',
        'infected_lunch_finish': '13:30',
        'infected_lunch_option': '1',
        'infected_lunch_start': '12:30',
        'infected_people': '1',
        'infected_start': '09:00',
        'inside_temp': '293.',
        'location_latitude': 46.20833,
        'location_longitude': 6.14275,
        'location_name': 'Geneva',
        'mask_type': 'Type I',
        'mask_wearing_option': 'mask_off',
        'mechanical_ventilation_type': '',
        'occupancy': '{}',
        'opening_distance': '0.2',
        'room_heating_option': '0',
        'room_number': '123',
        'room_volume': '75',
        'short_range_option': 'short_range_no',
        'short_range_interactions': '[]',
        'simulation_name': 'Test',
        'total_people': '10',
        'vaccine_booster_option': '0',
        'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
        'vaccine_option': '0',
        'vaccine_type': 'Ad26.COV2.S_(Janssen)',
        'ventilation_type': 'natural_ventilation',
        'virus_type': 'SARS_CoV_2',
        'volume_type': 'room_volume_explicit',
        'window_height': '2',
        'window_opening_regime': 'windows_open_permanently',
        'window_type': 'window_sliding',
        'window_width': '2',
        'windows_duration': '10',
        'windows_frequency': '60',
        'windows_number': '1',
    }

def baseline_raw_form_data() -> typing.Dict[str, typing.Union[str, float]]:
    # Note: This isn't a special "baseline". It can be updated as required.
    return {
        'activity_type': 'office',
        'air_changes': '',
        'air_supply': '',
        'ascertainment_bias': 'confidence_low',
        'calculator_version': calculator_version,
        'ceiling_height': '',
        'conditional_probability_viral_loads': '0',
        'event_month': 'January',
        'exposed_coffee_break_option': 'coffee_break_4',
        'exposed_coffee_duration': '10',
        'exposed_finish': '18:00',
        'exposed_lunch_finish': '13:30',
        'exposed_lunch_option': '1',
        'exposed_lunch_start': '12:30',
        'exposed_start': '09:00',
        'floor_area': '',
        'geographic_cases': 0,
        'geographic_population': 0,
        'hepa_amount': '250',
        'hepa_option': '0',
        'humidity': '0.5',
        'infected_coffee_break_option': 'coffee_break_4',
        'infected_coffee_duration': '10',
        'infected_dont_have_breaks_with_exposed': '1',
        'infected_finish': '18:00',
        'infected_lunch_finish': '13:30',
        'infected_lunch_option': '1',
        'infected_lunch_start': '12:30',
        'infected_people': '1',
        'infected_start': '09:00',
        'inside_temp': '293.',
        'location_latitude': 46.20833,
        'location_longitude': 6.14275,
        'location_name': 'Geneva',
        'mask_type': 'Type I',
        'mask_wearing_option': 'mask_off',
        'mechanical_ventilation_type': '',
        'occupancy': '{}',
        'opening_distance': '0.2',
        'room_heating_option': '0',
        'room_number': '123',
        'room_volume': '75',
        'short_range_option': 'short_range_no',
        'short_range_interactions': '[]',
        'simulation_name': 'Test',
        'total_people': '10',
        'vaccine_booster_option': '0',
        'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
        'vaccine_option': '0',
        'vaccine_type': 'Ad26.COV2.S_(Janssen)',
        'ventilation_type': 'natural_ventilation',
        'virus_type': 'SARS_CoV_2',
        'volume_type': 'room_volume_explicit',
        'window_height': '2',
        'window_opening_regime': 'windows_open_permanently',
        'window_type': 'window_sliding',
        'window_width': '2',
        'windows_duration': '10',
        'windows_frequency': '60',
        'windows_number': '1',
    }


def baseline_raw_occupancy_data() -> typing.Dict[str, typing.Union[str, float]]:
    # Note: This isn't a special "baseline". It can be updated as required.
    return {
        'activity_type': 'office',
        'air_changes': '',
        'air_supply': '',
        'ascertainment_bias': 'confidence_low',
        'calculator_version': calculator_version,
        'ceiling_height': '',
        'conditional_probability_viral_loads': '0',
        'event_month': 'January',
        'exposed_coffee_break_option': 'coffee_break_4',
        'exposed_coffee_duration': '10',
        'exposed_finish': '18:00',
        'exposed_lunch_finish': '13:30',
        'exposed_lunch_option': '1',
        'exposed_lunch_start': '12:30',
        'exposed_start': '09:00',
        'floor_area': '',
        'geographic_cases': 0,
        'geographic_population': 0,
        'hepa_amount': '250',
        'hepa_option': '0',
        'humidity': '0.5',
        'infected_coffee_break_option': 'coffee_break_4',
        'infected_coffee_duration': '10',
        'infected_dont_have_breaks_with_exposed': '1',
        'infected_finish': '18:00',
        'infected_lunch_finish': '13:30',
        'infected_lunch_option': '1',
        'infected_lunch_start': '12:30',
        'infected_people': '1',
        'infected_start': '09:00',
        'inside_temp': '293.',
        'location_latitude': 46.20833,
        'location_longitude': 6.14275,
        'location_name': 'Geneva',
        'mask_type': 'Type I',
        'mask_wearing_option': 'mask_off',
        'mechanical_ventilation_type': '',
        'occupancy': json.dumps({
            'virus_type': 'SARS_CoV_2', # All infected are infected by the same virus variant
            'cases': {
                'geographic_cases': 0,
                'geographic_population': 0,
                'ascertainment_bias': 'confidence_low',
            },
            'groups': [
                {
                    'identifier': "group_1",
                    'total_people': 5,
                    'infected': 2,
                    'presence': [
                        {'start_time': '08:00', 'finish_time': '12:00'},
                        {'start_time': '13:00', 'finish_time': '17:00'},
                    ],
                    'mask_type': 'Type I', # TODO: rename as mask_option (can also be 'No mask')
                    'mask_wearing_option': 'mask_off', # TODO: redundant
                    'vaccine_option': '0', # TODO: binary, redundant?
                    'vaccine_type': 'Ad26.COV2.S_(Janssen)',
                    'vaccine_booster_option': '0', # TODO: binary, redundant?
                    'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
                    'activity_type': 'custom',
                    'custom_activity': {
                        'physical_activity': "Seated",
                        'respiratory_activity': [
                            {'type': "Speaking", 'percentage': 1/2},
                            {'type': "Breathing",'percentage': 1/4},
                            {'type': "Shouting",'percentage': 1/4},
                        ],
                    },
                },
                {
                    'identifier': "group_2",
                    'total_people': 5,
                    'infected': 2,
                    'presence': [
                        {'start_time': '09:00', 'finish_time': '12:00'},
                    ],
                    'mask_type': 'Type I', # TODO: rename as mask_option (can also be 'No mask')
                    'mask_wearing_option': 'mask_on', # TODO: redundant
                    'vaccine_option': '0', # TODO: binary, redundant?
                    'vaccine_type': 'Ad26.COV2.S_(Janssen)',
                    'vaccine_booster_option': '0', # TODO: binary, redundant?
                    'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
                    'activity_type': 'office',
                    'custom_activity': '{}',
                },
                {
                    'identifier': "group_3",
                    'total_people': 1,
                    'infected': 1,
                    'presence': [
                        {'start_time': '07:00', 'finish_time': '11:00'},
                    ],
                    'mask_type': 'Type I', # TODO: rename as mask_option (can also be 'No mask')
                    'mask_wearing_option': 'mask_on', # TODO: redundant
                    'vaccine_option': '0', # TODO: binary, redundant?
                    'vaccine_type': 'Ad26.COV2.S_(Janssen)',
                    'vaccine_booster_option': '0', # TODO: binary, redundant?
                    'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
                    'activity_type': 'office',
                    'custom_activity': '{}',
                },
                {
                    'identifier': "group_4",
                    'total_people': 2,
                    'infected': 2,
                    'presence': [
                        {'start_time': '18:00', 'finish_time': '20:00'},
                    ],
                    'mask_type': 'Type I', # TODO: rename as mask_option (can also be 'No mask')
                    'mask_wearing_option': 'mask_on', # TODO: redundant
                    'vaccine_option': '0', # TODO: binary, redundant?
                    'vaccine_type': 'Ad26.COV2.S_(Janssen)',
                    'vaccine_booster_option': '0', # TODO: binary, redundant?
                    'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
                    'activity_type': 'office',
                    'custom_activity': '{}',
                },
                {
                    'identifier': "group_5",
                    'total_people': 1,
                    'infected': 0,
                    'presence': [
                        {'start_time': '10:00', 'finish_time': '14:00'},
                    ],
                    'mask_type': 'Type I', # TODO: rename as mask_option (can also be 'No mask')
                    'mask_wearing_option': 'mask_off', # TODO: redundant
                    'vaccine_option': '0', # TODO: binary, redundant?
                    'vaccine_type': 'Ad26.COV2.S_(Janssen)',
                    'vaccine_booster_option': '0', # TODO: binary, redundant?
                    'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
                    'activity_type': 'office',
                    'custom_activity': '{}',
                },
            ]
        }),
        'short_range_option': 'short_range_yes',
        'short_range_interactions': json.dumps([
            {
                'exposed_id': 'group_1',
                'infected_id': 'group_1',
                'activity_type': 'office',
                'custom_activity': '{}',
                'distance': '',
                'start_time': '08:00',
                'duration': '15',
            },
            {
                'exposed_id': 'group_1',
                'infected_id': 'group_2',
                'activity_type': 'office',
                'custom_activity': '{}',
                'distance': '',
                'start_time': '09:00',
                'duration': '15',
            },
            {
                'exposed_id': 'group_1',
                'infected_id': 'group_2',
                'activity_type': 'custom',
                'custom_activity': {
                    'physical_activity': "Standing",
                    'respiratory_activity': [
                        {'type': "Speaking", 'percentage': 1/2},
                        {'type': "Breathing",'percentage': 1/4},
                        {'type': "Shouting",'percentage': 1/4},
                    ],
                },
                'distance': '',
                'start_time': '10:00',
                'duration': '30',
            },
            {
                'exposed_id': 'group_2',
                'infected_id': 'group_1',
                'activity_type': 'custom',
                'custom_activity': {
                    'physical_activity': "Light activity",
                    'respiratory_activity': [
                        {'type': "Speaking", 'percentage': 1/6},
                        {'type': "Breathing",'percentage': 1/2},
                        {'type': "Shouting",'percentage': 1/3},
                    ],
                },
                'distance': '',
                'start_time': '10:00',
                'duration': '30',
            },
        ]),
        'opening_distance': '0.2',
        'room_heating_option': '0',
        'room_number': '123',
        'room_volume': '75',
        'simulation_name': 'Test',
        'total_people': '10',
        'vaccine_booster_option': '0',
        'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
        'vaccine_option': '0',
        'vaccine_type': 'Ad26.COV2.S_(Janssen)',
        'ventilation_type': 'natural_ventilation',
        'virus_type': 'SARS_CoV_2',
        'volume_type': 'room_volume_explicit',
        'window_height': '2',
        'window_opening_regime': 'windows_open_permanently',
        'window_type': 'window_sliding',
        'window_width': '2',
        'windows_duration': '10',
        'windows_frequency': '60',
        'windows_number': '1',
    }

def reduced_baseline_raw_form_data_dynamic_occupancy() -> typing.Dict[str, typing.Union[str, float]]:
    # Contains the exact same information as baseline_raw_form_data_dynamic_occupancy, but with redundant variables removed
    return {
        'simulation_name': 'Test',
        'calculator_version': calculator_version,
        'environment': json.dumps({
            # Location
            'location_name': 'Geneva',
            'location_latitude': 46.20833,
            'location_longitude': 6.14275,
            'room_number': '123',
            # Room volume
            'room_volume': '75', # if not 'ceiling_height' and 'floor_area'
            'ceiling_height': '', # if not 'room_volume'
            'floor_area': '', # if not 'room_volume'
            # Temperature
            'event_month': 'January',
            'inside_temp': '293.',
            # Humidity
            'room_heating_option': '0',
            'humidity': '0.5',
            # Ventilation and air filtration
            'ventilation_type': 'natural_ventilation',
            'opening_distance': '0.2',
            'window_height': '2',
            'window_type': 'window_sliding',
            'window_width': '2',
            'windows_duration': '10',
            'windows_frequency': '60', # <= windows_duration if windows open permanently
            'windows_number': '1', # TODO: allow different sizes of windows in dict?
            'mechanical_ventilation_type': '',
            'air_changes': '',
            'air_supply': '',
            'hepa_amount': '250',
        }),
        'occupancy': json.dumps({
            'virus_type': 'SARS_CoV_2', # All infected are infected by the same virus variant
            'cases': {
                'geographic_cases': 0,
                'geographic_population': 0,
                'ascertainment_bias': 'confidence_low',
            },
            'groups': [
                {
                    'identifier': "group_1",
                    'total_people': 5,
                    'infected': 2,
                    'presence': [
                        {'start_time': '09:00', 'finish_time': '12:00'},
                        {'start_time': '13:00', 'finish_time': '17:00'},
                    ],
                    'mask_type': 'Type I', # TODO: rename as mask_option (can also be 'No mask')
                    'vaccine_type': 'Ad26.COV2.S_(Janssen)',
                    'vaccine_booster_type': 'AZD1222_(AstraZeneca)',
                    'activity_type': 'office',
                    'custom_activity': '{}',
                },
                {
                    'identifier': 'group_2',
                    'total_people': ...
                },
            ]
        }),
        'short_range_interactions': json.dumps([
            {
                'exposed_id': 'group_1',
                'n_exposed': 1,
                'infected_id': 'group_2',
                'activity_type': 'office',
                'custom_activity': '{}',
                'distance': '',
                'start_time': '08:00',
                'duration': '15',
            },
            {
                'exposed_id': 'group_1',
                'n_exposed': 2,
                'infected_id': 'group_2',
                'activity_type': 'office',
                'custom_activity': '{}',
                'distance': '',
                'start_time': '09:00',
                'duration': '15',
            },
        ]),
        'report_options': json.dumps({
            'conditional_probability_viral_loads': '0', # show infection probability conditional on viral load distribution
            'short_range_option': '0', 
        })
    }

cast_class_fields(VirusFormData)
