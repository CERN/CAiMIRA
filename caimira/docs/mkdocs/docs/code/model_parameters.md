# CAiMIRA Parameters for Viral Transmission
The CAiMIRA model relies on more than 30 deterministic and random variables, some of which rely in user information.
This page lists the main parameters used to model viral transmission.
Values and parameters of probability distributions that are not user-defined are stored in `data_registry` or directly hardcoded into `models`. 
All random variables are Monte Carlo sampled and stored as _VectorisedFloat for computations in `models`. 
See `data_registry` for scientific literature supporting the parameters.

Note that the variables are organized in sections reflecting their physical interpretation, and not the model architecture. 
For details on the modelling on viral transmission, see **[Physics of Viral Transmission](./viral_transmission.md)**.

## Virus

| Variable | Random | Symbol | Dependent user input |
|---|---|---|---|
| Half-life of virus | No<sup>1</sup> | $t_{\frac{1}{2}}$ | Type of virus, humidity, inside temperature |
| Infectious dose | Yes | $\mathrm{ID}_{50}$ | Type of virus<sup>2</sup> |
| Transmissibility factor | No | $T_\mathrm{VOC}$ | Type of virus |
| Viable to RNA ratio | Yes | $\mathrm{r_{inf}}$ | Type of virus<sup>2,3</sup> |
| Viral load in sputum | Yes | $\mathrm{vl_{inf}}$ | Type of virus<sup>2,3</sup> |

## Infected ($e$-th population)

| Variable | Random | Symbol | Dependent user input |
|---|---|---|---|
| BLO factors | No | $f_{j,i}$ | Expiratory activities |
| Exhalation rate | Yes | $\mathrm{BR}_{\mathrm{k},\mathrm{out},e}$ | Physical activity |
| Fraction of time performing each expiratory activity $j$ | No | $a_j$ | Expiratory activities |
| Height of mouth | No | $h_\mathrm{inf}$ | None |
| Host immunity | No | $\mathrm{HI}_{\mathrm{inf},e}$ | Host immunity |
| Outwards face mask efficiency | If using cloth<sup>4</sup> | $\eta_{\mathrm{out}}$ | Type of face mask |
| Presence | No | $t$ | Present times (may be incremental) |
| Range of the long-range particle diameter distribution | No | $D_\mathrm{min}$, $D_\mathrm{max}$ | None |

## Exposed ($e$-th population)

| Variable | Random | Symbol | Dependent user input |
|---|---|---|---|
| Host immunity | No | $\mathrm{HI}_{\mathrm{exp},e}$ | Host immunity |
| Inhalation rate | Yes | $\mathrm{BR}_{\mathrm{k},\mathrm{in},e}$ | Physical activity |
| Inwards face mask efficiency | Yes | $\eta_{\mathrm{in}}$ | Type of face mask |
| Particle deposition factor | Yes | $f_{\mathrm{dep}}(D)$ | No user input, but depends on the evaporation factor |
| Presence | No | $t$ | Present times (may be incremental) |

## Environment

| Variable | Random | Symbol | Dependent user input |
|---|---|---|---|
| Air exchange | No<sup>5</sup> | $\lambda_{\mathrm{ACH}}(t)$ | Indoor temperature, outdoor temperature (from location and month), air filtration efficiency, window type, number and dimensions |
| Evaporation factor | No | $f_{\mathrm{evp}}$ | None |
| Minimum background concentration | No | $C_\mathrm{min}$ | None |
| Room volume | No | $V_r$ | Room volume or dimensions |

## Short-range

| Variable | Random | Symbol | Dependent user input |
|---|---|---|---|
| BLO factors | No | $f_{j,i}$ | Short-range expiratory activities |
| Duration | No | $t$ | Duration in minutes |
| Exhalation rate | Yes | $\mathrm{BR}_{\mathrm{k},\mathrm{out}}$ | Short-range physical activity |
| Fraction of time performing each expiratory activity $j$ | No | $a_j$ | Short-range expiratory activities |
| Inhalation rate | Yes | $\mathrm{BR}_{\mathrm{k},\mathrm{in}}$ | Short-range physical activity |
| Interpersonal distance | Yes | $x$ | None<sup>6</sup> |
| Mouth diameter | No | $D_m$ | None |
| Range of the short-range particle diameter distribution | No | $D_\mathrm{min}$, $D_\mathrm{max}$ | None |
| Streamwise and radial penetration coefficients | No | $\beta_{\mathrm{x1}}$, $\beta_{\mathrm{r1}}$, $\beta_{\mathrm{r2}}$ | None |

## Notes

1. Random if indoor temperature and/or humidity are passed as random. Currently both are hardcoded in `models` as single deterministic values.
2. All COVID-19 variants currently implemented in CAiMIRA are assumed to yield the same viral load, viable to RNA ratio and infectious dose.
3. In the future, the product of viral load and viable to RNA ratio will be replaced by a function sampling values for the viable viral load. By accounting for the symptomatic stage of the infected, the new function will reduce the variability of the samples.
4. For the two other face mask options ('FFP2' and 'Type I'), $\eta_{\mathrm{out}}$ is a function of the particle diameter and is not treated as a separate random variable.
5. Not allowed to be random as long as we Monte Carlo integrate over the particle diameter.
6. The interpersonal distance is only used when specifying short-range interactions.