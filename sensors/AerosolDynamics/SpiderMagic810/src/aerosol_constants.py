## Parameters for mobility / size calculations

e_c = 1.60218 * 10**-19  # elementary charge [C]
e_0 = 8.854187817e-12  # dielectric constant [F/m]
k_Bltz = 1.380658e-23  # Boltzmann constant [J/K]
g = 9.80665  # gravitational acceleration [m/s^2]

d_gas = dict(
    # Air
    air=dict(
        P_r=101.3,  # reference pressure [kPa]
        T_r=296.15,  # reference temperature [K]
        Suth=110.4,  # Sutherland const. [K]
        R_specific=287.053,  # specific gas constant [J/(kg·K)]
        # lam_r=6.73 * 1e-8,  # reference mean free path [m]
        mu_r=1.83 * 1e-5,  # reference gas viscosity [kg/m-s]
    ),
    # Nitrogen
    n2=dict(
        P_r=101.3,  # reference pressure [kPa]
        T_r=273,  # reference temperature [K]
        Suth=107,  # Sutherland const. [K]
        R_specific=296.80,  # specific gas constant [J/(kg·K)]
        # lam_r=6.73 * 1e-8,  # reference mean free path [m]
        mu_r=1.663 * 1e-5,  # reference gas viscosity [kg/m-s]
    ),
    # Argon
    ar=dict(
        P_r=101.3,  # reference pressure [kPa]
        T_r=273,  # reference temperature [K]
        Suth=114,  # Sutherland const. [K]
        R_specific=208.13,  # specific gas constant [J/(kg·K)]
        # lam_r=6.73 * 1e-8,  # reference mean free path [m]
        mu_r=2.125 * 1e-5,  # reference gas viscosity [kg/m-s]
    ),
)


# fitting parameters Wiedensohler (1988), cols correspond to charge states -2 to +2
# ------------- | n = -2  |  n=-1  |  n=0  |  n=+1   |  n=+2  | -----------
alpha_Wdnslr = [
    [-26.3328, -2.3197, -0.0003, -2.3484, -44.4756],
    [+35.9044, +0.6175, -0.1014, +0.6044, +79.3772],
    [-21.4608, +0.6201, +0.3073, +0.4800, -62.8900],
    [+7.0867, -0.1105, -0.3372, +0.0013, +26.4492],
    [-1.3088, -0.1260, +0.1023, -0.1553, -5.7480],
    [+0.1051, +0.0297, -0.0105, +0.0320, +0.5049],
]

# Soft X-Ray fitting parameters Tigges (2014), cols correspond to charge states -2 to +2
# ------------- | n = -2  |  n=-1  |  n=0  |  n=+1   |  n=+2  | -----------
alpha_SXR = [
    [-30.61558, -2.33509, +0.00163, -2.35889, -27.25320],
    [+46.33885, +0.43635, -0.11384, +0.45169, +38.47963],
    [-31.18191, +1.08654, +0.33393, +0.99798, -24.27128],
    [+11.39070, -0.55679, -0.35714, -0.48173, +8.44162],
    [-2.22028, +0.04981, +0.10770, +0.02631, -1.60589],
    [+00.17935, +0.00551, -0.01082, +0.00804, +00.12917],
]
