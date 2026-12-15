import typing
import numpy as np
import scipy.stats as stats
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, NullFormatter

import caimira.ventilation.get_models as get_models
import caimira.ventilation.model_response as model_response
import caimira.ventilation.find_requirements as find_requirements
from caimira.ventilation.scenarios import ScenarioVar

figsize_prob = (10,6)
figsize_conc = (10,6)
titlesize = 16
fontsize = 14
ticksize = 12

def plot_pi_new_cases(
    scenario_func: function,
    measures: list,
    air_exch_list: list[float] = list(range(0, 60, 2)),
    title: str = "",
    save_to: typing.Optional[str] = None,
    measure_labels: typing.Optional[list[str]] = None,
    y_scale: str = "log",        # "log", "sqrt" or "linear"
    n_sqrt_ticks: int = 6,       # only used for "sqrt"
    legend_offset: float = -0.22,  # vertical position of the legend below the axes
    ):

    if measure_labels is None:
        measure_labels = [str(m) for m in measures]

    fig, ax = plt.subplots(1, 1, figsize=figsize_prob)
    colors = plt.cm.tab10.colors

    n_exposed_ref = None
    all_probs = []

    for i, (measure, label) in enumerate(zip(measures, measure_labels)):
        scenario, lim, _, _ = scenario_func(measure)
        _, infected, exposed = scenario
        n_exposed = exposed.number

        if infected.number != 1:
            print(f"WARNING: Computing expected new cases from {infected.number} infected for {title}.")

        if n_exposed_ref is None:
            n_exposed_ref = n_exposed
        elif n_exposed != n_exposed_ref:
            print(f"Warning: number of exposed differs for '{label}' "
                  f"({n_exposed} vs {n_exposed_ref}); the right axis uses {n_exposed_ref}.")

        cadr = find_requirements.ACH_to_CADR(air_exch_list, scenario)

        infection_probability = [
            model_response.calculate_infection_probability(air_exch_values=[air_exch], scenario=scenario)
            for air_exch in air_exch_list
        ]
        all_probs.extend(infection_probability)

        ax.plot(
            cadr,
            infection_probability,
            linewidth=2,
            color=colors[i % len(colors)],
            label=label,
        )

    if y_scale == "log" and lim <= 0:
        print(f"Skipping limit line P(I) = {lim}: not drawable on a log axis.")
    else:
        ax.axhline(y=lim, color="k", linestyle="--", label=f"P(I) = {lim:.1%}")

    pct = FuncFormatter(lambda v, _: f"{v * 100:g}%")
    cases = FuncFormatter(lambda v, _: f"{v:g}")

    # y scale, set before creating the secondary axis
    if y_scale == "log":
        positive = [p for p in all_probs if p > 0] + ([lim] if lim > 0 else [])
        lo = int(np.floor(np.log10(min(positive))))
        hi = int(np.ceil(np.log10(max(positive))))
        ax.set_yscale("log")
        ax.set_ylim(10.0 ** lo, 10.0 ** hi)
        ax.set_yticks(10.0 ** np.arange(lo, hi + 1))      # one tick per decade = evenly spaced
        ax.yaxis.set_major_formatter(pct)
        ax.yaxis.set_minor_formatter(NullFormatter())
    elif y_scale == "sqrt":
        ymax = max(max(all_probs), lim) * 1.05
        ax.set_yscale(
            "function",
            functions=(lambda y: np.sqrt(np.clip(y, 0, None)), lambda y: np.square(y)),
        )
        ax.set_ylim(0, ymax)
        ticks = ymax * np.linspace(0, 1, n_sqrt_ticks) ** 2   # equal steps in sqrt space
        ax.set_yticks([float(f"{t:.2g}") for t in ticks])     # rounded to 2 significant digits
        ax.yaxis.set_major_formatter(pct)
        ax.yaxis.set_minor_formatter(NullFormatter())
    elif y_scale != "linear":
        raise ValueError(f"Unknown y_scale: {y_scale}")

    # Axes
    ax.set_xlabel("CADR [L/s/person]", fontsize=fontsize)
    ax.set_ylabel("Infection probability P(I)", fontsize=fontsize)
    ax.tick_params(axis="both", labelsize=ticksize)
    ax.grid(True, linestyle="--", alpha=0.6)

    # Right axis: expected new cases = P(I) * number of exposed (inherits the parent's scale)
    ax_cases = ax.secondary_yaxis(
        "right",
        functions=(lambda p: p * n_exposed_ref, lambda c: c / n_exposed_ref),
    )
    ax_cases.set_ylabel("Expected new cases", fontsize=fontsize)
    ax_cases.tick_params(axis="y", labelsize=ticksize)
    if y_scale != "linear":
        ax_cases.yaxis.set_major_formatter(cases)
        ax_cases.yaxis.set_minor_formatter(NullFormatter())

    # Legend underneath the plot, all entries side by side in one row
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, legend_offset),
        ncol=len(handles),
        fontsize=fontsize,
        frameon=False,
        columnspacing=1.2,
        handlelength=1.5,
    )

    ax.set_title(title, fontsize=titlesize)
    fig.tight_layout()

    if save_to:
        fig.savefig(save_to, bbox_inches="tight")   # keeps the legend from being cropped
    plt.show()

def plot_probabilities(
    scenario: ScenarioVar,
    lim_probability_infection_list: list[float],  
    air_exch_list: list[float] = list(range(0, 60, 2)),
    title: str = "",
    plot_dose: bool = False,
    save_to: typing.Optional[str] = None,
    both_axis: bool = False,
    ):

    infection_probability = [model_response.calculate_infection_probability(air_exch_values=[air_exch], scenario=scenario) for air_exch in air_exch_list]
    
    clean_air_per_sec_per_pers = find_requirements.ACH_to_CADR(air_exch_list, scenario)
    
    print(f"60 ACH   =>   P(I) = {model_response.calculate_infection_probability(air_exch_values=[60], scenario=scenario)*100:.2f}%, Dose = {model_response.calculate_deposited_exposure(air_exch_values=[60], scenario=scenario):.2f}")

    fig, ax1 = plt.subplots(1, 1, figsize=figsize_prob)

    if plot_dose:
        dose_list = [model_response.calculate_deposited_exposure(air_exch_values=[air_exch], scenario=scenario) for air_exch in air_exch_list]
        ax2 = ax1.twinx()

        ax2.plot(
            air_exch_list,
            dose_list,
            linewidth=2,
            color="tab:red",
            label="Dose",
            linestyle="--"
        )
        ax2.set_ylabel('Viral dose', color='tab:red', fontsize=fontsize)
        ax2.tick_params(axis='y', labelcolor='tab:red', labelsize=ticksize)

    if both_axis:
        ax1.plot(
            air_exch_list,
            infection_probability,
            linewidth=2,
            color="tab:blue",
            label="Infection probability P(I)"
        )

        ax1.set_xlabel("air exchange per hour", fontsize=fontsize)
        ax1.set_xticks(np.arange(0, air_exch_list[-1]+5, 5))

        ax2 = ax1.twiny()
        ax2.plot(
                clean_air_per_sec_per_pers,
                infection_probability,
                linewidth=2,
                color="tab:blue",
                label="Infection probability P(I)"
            )
        ax2.set_xlabel("CADR [L/s/person]", fontsize=fontsize)
        ax2.tick_params(axis='x', labelsize=ticksize)
        ax2.xaxis.set_ticks_position('bottom')
        ax2.xaxis.set_label_position('bottom')
        ax2.spines['bottom'].set_position(('outward', 40))
        ax2.spines['top'].set_visible(False)

    else:
        ax1.plot(
                clean_air_per_sec_per_pers,
                infection_probability,
                linewidth=2,
                color="tab:blue",
                label="Infection probability P(I)"
            )
        ax1.set_xlabel("CADR [L/s/person]", fontsize=fontsize)
        ax1.tick_params(axis='x', labelsize=ticksize)
        ax1.set_xticks(np.arange(0, clean_air_per_sec_per_pers[-1]+5, 5))

    ax1.set_ylabel('Infection probability P(I)', color='tab:blue', fontsize=fontsize)
    ax1.tick_params(axis='y', labelcolor='tab:blue', labelsize=ticksize)
    ax1.tick_params(axis='x', labelsize=ticksize)
    ax1.grid(True, linestyle="--", alpha=0.6)
    ax1.tick_params(axis='x', labelsize=ticksize)

        
    for lim_probability_infection in lim_probability_infection_list:
        ax1.axhline(y=lim_probability_infection, color='k', linestyle='--', label=f'P(I) = {lim_probability_infection:.1%}')
        # if lim_probability_infection > 0:
            # lim_air_exch, probability = find_requirements.find_constant_air_exch(scenario, lim_probability_infection, hi=air_exch_list[-1])

            # ax1.plot(
            #     lim_air_exch,
            #     probability,
            #     "o",
            #     color="k",
            #     markersize=8,
            # )

            # ax1.annotate(
            #     #f"P(I) limit: {lim*100}% \n({lim_air_exch:.1f}, {probability:.2%})",
            #     f"({lim_air_exch:.1f}, {probability:.1%})",
            #     xy=(lim_air_exch, probability),
            #     xytext=(5, 5),           
            #     textcoords="offset points",
            #     fontsize=fontsize,
            #     color="k"
            # )

            # if plot_dose:
            #     dose = model_response.calculate_deposited_exposure(air_exch_values=[lim_air_exch], scenario=scenario)

            #     ax2.plot(
            #         lim_air_exch,
            #         dose,
            #         "o",
            #         color="k",
            #         markersize=8,
            #     )

            #     ax2.annotate(
            #         f"({lim_air_exch:.1f}, {dose:.1f})",
            #         xy=(lim_air_exch, dose),
            #         xytext=(5, 5),           
            #         textcoords="offset points",
            #         fontsize=fontsize,
            #         color="k"
            #     )

    lines = ax1.get_lines()
    if plot_dose:
        lines += ax2.get_lines()
    labels = [line.get_label() for line in lines]
    ax1.legend(lines, labels, fontsize=fontsize) # type: ignore
    plt.title(title, fontsize=titlesize)
    plt.tight_layout()
    if save_to:
        plt.savefig(save_to)
    plt.show()

def plot_model_concentration_results(
        scenario: ScenarioVar,
        air_exch_list: list[float],
        vent_transition_times: typing.Optional[list] = None, 
        max_CO2: typing.Optional[float] = None,
        title: str = "",
        viral_values: bool = True, 
        CO2_values: bool = True,
        deterministic_CO2: bool = True,
        plot_air_exch: bool = True,
        plot_clean_air_delivery: bool = True,
        save_to: typing.Optional[str] = None,
    ):
    if not isinstance(air_exch_list, list):
        air_exch_list = [air_exch_list]
        
    if not vent_transition_times:
        vent_transition_times = model_response.first_vent_transition_times(scenario)
    axviral_ymax = 0.
    _, times, concentrations, pi = model_response.model_concentration_results(scenario, air_exch_list, vent_transition_times, viral_values, CO2_values, deterministic_CO2)
    concentrations_viral, concentrations_CO2 = concentrations
    ############ Combined plot: Viral concentration + CO2 ############
    _, axviral = plt.subplots(figsize=figsize_conc)

    # ===== Viral concentration (LEFT AXIS) =====
    mean_viral = [np.mean(c) for c in concentrations_viral]
    axviral.plot(
        times,
        mean_viral,
        color='tab:blue',
        label='Viral concentration'
    )
    axviral.set_xlabel('Time of day', fontsize=fontsize)
    axviral.set_ylabel('IRP / m³', color='tab:blue', fontsize=fontsize)
    axviral.tick_params(axis='y', labelcolor='tab:blue', labelsize=ticksize)
    if max(mean_viral)*1.1 > axviral_ymax:
        axviral_ymax = max(mean_viral)*1.1
    axviral.set_ylim((0,axviral_ymax))

    clean_air_delivery = find_requirements.ACH_to_CADR(air_exch_list, scenario)
    print(f"Air changes per hour: {[round(air_exch, 2) for air_exch in air_exch_list]}")
    print(f"Clean air delivery (L/s/person): {[round(cld, 2) if type(cld)==float else cld for cld in clean_air_delivery]}")

    axes = []
    if CO2_values:
        axco2 = axviral.twinx()
        if isinstance(concentrations_CO2[0], float):
            mean_CO2 = concentrations_CO2
        else:
            mean_CO2 = [np.mean(c) for c in concentrations_CO2]
        print(f"Max CO₂: {np.max(mean_CO2):.2f}")
        axco2.plot(
            times,
            mean_CO2,
            color='tab:red',
            label='CO₂ concentration'
        )
        axco2.set_ylabel('ppm', color='tab:red', fontsize=fontsize)
        axco2.tick_params(axis='y', labelcolor='tab:red', labelsize=ticksize)
        axco2_ymax = 0.
        if deterministic_CO2:
            new_axco2_ymax = max(concentrations_CO2)*1.1
            if new_axco2_ymax > axco2_ymax:
                axco2_ymax = new_axco2_ymax
            axco2.set_ylim((440,axco2_ymax))
        else:
            new_axco2_ymax = max([np.quantile(c, 0.95) for c in concentrations_CO2])*1.1
            if new_axco2_ymax > axco2_ymax:
                axco2_ymax = new_axco2_ymax
            axco2.set_ylim((440,axco2_ymax))

            axco2.fill_between(
                times,
                [np.quantile(c, 0.05) for c in concentrations_CO2],
                [np.quantile(c, 0.95) for c in concentrations_CO2],
                color='tab:red',
                alpha=0.2
            )
        axes.append(axco2)

        if max_CO2:
            axco2.axhline(y=max_CO2, color='k', linestyle='--', label=f'Max CO₂ {max_CO2:.0f}')

    if CO2_values and (plot_air_exch or plot_clean_air_delivery):
        axco2.spines["right"].set_visible(False)
        axco2.spines["left"].set_visible(True)
        axco2.yaxis.set_label_position("left")
        axco2.yaxis.set_ticks_position("left")
        axco2.spines["left"].set_position(("outward", 60))
            
    if plot_air_exch:
        axaex = axviral.twinx()
        extended_air_exch_list = find_requirements.carry_forward_air_change_times(air_exch_list, vent_transition_times, times)

        assert len(times) == len(extended_air_exch_list) + 1
        extended_air_exch_list.append(extended_air_exch_list[-1])
        axaex.plot(
            times,
            extended_air_exch_list,
            color='tab:green',
            label='air exchange per hour'
        )
        axaex.set_ylabel('air exchange per hour', color='tab:green', fontsize=fontsize)
        axaex.tick_params(axis='y', labelcolor='tab:green', labelsize=ticksize)
        axaex_ymax = 0.

        new_axaex_ymax = max(extended_air_exch_list)*1.15
        if new_axaex_ymax > axaex_ymax:
            axaex_ymax = new_axaex_ymax
        if axaex_ymax != np.inf:
            print(axaex_ymax, type(axaex_ymax))
            axaex.set_ylim((0,axaex_ymax))
        axes.append(axaex)

    if plot_clean_air_delivery:
        axcad = axviral.twinx()
        extended_air_exch_list = find_requirements.carry_forward_air_change_times(air_exch_list, vent_transition_times, times)
        clean_air_delivery = find_requirements.ACH_to_CADR(extended_air_exch_list, scenario)

        assert len(times) == len(clean_air_delivery) + 1
        clean_air_delivery.append(np.inf)
        clean_air_delivery_float = list(np.where(np.isfinite(np.array(clean_air_delivery)), np.array(clean_air_delivery), np.nan))
        axcad.plot(
            times,
            clean_air_delivery_float,
            color='tab:green',
            label='CADR'
        )
        axcad.set_ylabel('L/s/person', color='tab:green', fontsize=fontsize)
        axcad.tick_params(axis='y', labelcolor='tab:green', labelsize=ticksize)
        axcad_ymax = 0.

        new_axcad_ymax = max(clean_air_delivery_float)*1.2
        if new_axcad_ymax > axcad_ymax:
            axcad_ymax = new_axcad_ymax
        axcad.set_ylim((0,axcad_ymax*1.5))
        axes.append(axcad)

        if plot_air_exch:
            axcad.spines["right"].set_position(("outward", 60))

    axviral.text(
    0.95, 0.05,                     # (x, y) in axes coordinates
    f"P(I)={pi:.2%}",
    transform=axviral.transAxes,       # use axes fraction (0–1)
    fontsize=fontsize,
    ha='right',                    # align right
    va='bottom',                   # align bottom
    bbox=dict(
        boxstyle="round",
        facecolor="white",
        alpha=0.8
    )
)

    axviral.tick_params(axis='x', labelsize=ticksize)
    lines = axviral.get_lines()
    for ax in axes:
        lines += ax.get_lines()

    labels = [line.get_label() for line in lines]
    axviral.legend(lines, labels, loc='upper center', bbox_to_anchor=(0.5, -0.1), ncol=4, fontsize=fontsize) # type: ignore
    plt.title(title, fontsize=titlesize)
    plt.tight_layout()
    if save_to:
        plt.savefig(save_to)
    plt.show()

def confidence_interval(air_exch, transition_times, scenario, confidence_level = 0.95, SAMPLE_SIZE=250000):
    pis = [
        np.nanmean(
            get_models.get_exposure_model(
                air_exch,
                transition_times,
                scenario,
            ).build_model(SAMPLE_SIZE).infection_probability()
        )
        for _ in range(100)
    ]
    return stats.t.interval(confidence_level, df=len(pis)-1, loc=np.mean(pis), scale=np.std(pis, ddof=1) / np.sqrt(len(pis)))