# Parameters of the CAiMIRA model
The CAiMIRA model relies on about xx deterministic and random variables, of which about xx are defined from information the user gives about the scenario. 
Values and parameters of probability distributions that are not user-defined are stored in `data_registry` or directly hardcoded into `models`. 
See `data_registry` for scientific literature supporting the parameters.

The exact number of variables included in the computations varies depending on the scenario complexity. 
The following table lists all fixed and random variables that might be included in the computations, and what user information relates to the parameter.
For random variables, the table lists the parameters of the variable's probability density function (pdf). 
While the pdf-type of a random variables is fixed in `data_registry`, the parameters of the pdf may depend on the user input.
All random variables are Monte Carlo sampled and stored as _VectorisedFloat for computations in `models`. 

| Variable | Random | Symbol | Probability Distribution| Dependent User Parameters |
|-------------|--------|-------|-------|-----|
| Particle diameter | Yes | $D$ | Log-normal mixture | Expiratory activity of the infected, long-range or short-range interaction<sup>1</sup> |
| Interpersonal distance | Yes | $x$ | Log-normal | None<sup>2</sup> |
| Viral load inside the infected | Yes | $\mathrm{vl_{inf}}$ | Gaussian Kernel density estimation from dataset | None<sup>3,4</sup> |
| Viable to RNA ratio | Yes | $\mathrm{r_{inf}}$ | Uniform | None<sup>3,4</sup> |
| Infectious Dose | Yes | $\mathrm{ID}_{50}$ | Uniform | None<sup>3</sup> |
| Exhalation rate (infected) | Yes | $\mathrm{BR_{k,out}}$ | log-normal distribution | Physical activity of the infected | 
| Inhalation rate (exposed) | Yes | $\mathrm{BR_{k,in}}$ | log-normal distribution | Physical activity of the exposed |
| Outwards face mask efficiency (infected's face mask) | Sometimes | $\eta_{\mathrm{out}}$ | Uniform<sup>5</sup> | Type of face mask |
| Inwards face mask efficiency (exposed's face mask) | Yes | $\eta_{\mathrm{in}}$ | Uniform | Type of face mask |

<sup>1</sup>
The probability distribution of $D$ is truncated using different limits at long-range and short-range.
The truncation limits are determined solely by the interaction type (long-range or short-range) and not on the exact interpersonal distance.

<sup>2</sup>
The interpersonal distance is only used when specifying short-range interactions.

<sup>3</sup>
Theoretically, these probability distributions may depend on the virus variant. 
However, every (COVID-19) virus variants currently implemented in CAiMIRA is assumed to yield the same viral load, viable to RNA ratio, and infectious dose.

<sup>4</sup>
In the future, the product of the viral load and viable to RNA ratio will be replaced by a function sampling values for the viable viral load. 
By accounting for symptomatic stage of the infected, the new function will reduce the variability of the samples.

<sup>5</sup>
The outwards face mask efficiency is sampled from a uniform distribution, as indicated above, only for the 'Cloth' face mask. 
For the two other face mask options ('FFP2' and 'Type I') $\eta_{\mathrm{out}}$ is a function of the particle diameter and not assumed to be a separate random variable.
