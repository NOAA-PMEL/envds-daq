# ======== functions for Aerosol properties calculations ========
from . import aerosol_constants as cns
import numpy as np
import numpy.typing as npt
from scipy.optimize import fsolve


class Aerosol:
    def __init__(self, T: float, P: float, gas: str = "air"):
        self.T = T
        self.P = P
        self.gas = gas

        self.T_K = T + 273.15  # Temperature in [K]
        self.P_Pa = P * 1000  # Pressure in [Pa]

        # dictionary with gas properties
        if gas.lower() == "air":
            self.d_gas = cns.d_gas["air"]
        elif gas.lower() in ["n2", "nitrogen"]:
            self.d_gas = cns.d_gas["n2"]
        elif gas.lower() in ["ar", "argon"]:
            self.d_gas = cns.d_gas["ar"]
        else:
            self.d_gas = cns.d_gas["air"]

    def rho_g(self) -> float:
        """Returns the gas density [kg/m^3]"""
        return self.P_Pa / self.T_K / self.d_gas["R_specific"]

    def mu_g(self) -> float:
        """Returns the gas viscosity [kg/m-s]"""
        mu = (
            self.d_gas["mu_r"]
            * (self.d_gas["T_r"] + self.d_gas["Suth"])
            / (self.T_K + self.d_gas["Suth"])
            * (self.T_K / self.d_gas["T_r"]) ** (3 / 2)
        )
        return mu

    def lambda_g(self) -> float:
        """Returns the gas mean free path [m] according to Jennings, S.G. (1988)"""
        mu = self.mu_g()  # gas viscosity
        rho_g = self.rho_g()  # gas density
        u = 0.4987445  # scaling constant
        return np.sqrt(np.pi / 8) * mu / u / np.sqrt(rho_g * self.P_Pa)

    def Kn(
        self, Dp: float | list | npt.NDArray[np.float64]
    ) -> float | npt.NDArray[np.float64]:
        """Returns the Knudsen number"""
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        Dp_SI = Dp * 1e-9
        Kn = 2 * self.lambda_g() / Dp_SI

        return Kn

    def Cc(
        self, Dp: float | list | npt.NDArray[np.float64]
    ) -> float | npt.NDArray[np.float64]:
        """Returns the Cunningham correction factor"""
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        Cc_alpha, Cc_beta, Cc_gamma = 1.142, 0.558, 0.999  # Cc constants
        Kn = self.Kn(Dp)
        Cc = 1 + Kn * (Cc_alpha + Cc_beta * np.exp(-Cc_gamma / Kn))

        return Cc

    def Dp_to_Zp(
        self, Dp: float | list | npt.NDArray[np.float64], n_ch: int = 1
    ) -> float | npt.NDArray[np.float64]:
        """Returns particle electrical mobility of input Dp [nm] and charge state[-]"""
        # Dp = np.array([Dp]).flatten()
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        Dp_SI = Dp * 1e-9  # particle size in [m]
        Cc = self.Cc(Dp)
        mu_g = self.mu_g()
        Zp = n_ch * cns.e_c * Cc / (3 * np.pi * mu_g * Dp_SI)

        return Zp

    @staticmethod
    def Zp_to_Cc_approx(
        Zp: float | list | npt.NDArray[np.float64], n_ch: int = 1, p_kPa: float = 101.3
    ) -> float | npt.NDArray[np.float64]:
        """Returns approximate Cunningham slip correction factor"""

        Zp = np.array(Zp) if isinstance(Zp, list) else Zp

        # use equivalent Zp to account for absolute pressure and # of charges
        p_ref = 101.3
        Zp_eqv = (Zp / n_ch) * (p_ref / p_kPa)

        # fit function coefficients
        a = 1.50036238e04
        b = 4.95300428e-01
        c = -2.46693097e-01
        d = -2.63507046e00

        # get approximate Cc
        Cc_guess = 1 + a * (Zp_eqv) ** b + c * np.log10(Zp_eqv) + d

        return Cc_guess

    def Zp_to_Dp(
        self,
        Zp: float | list | npt.NDArray[np.float64],
        n_ch: int = 1,
        xtol: float = 1e-5,
    ) -> float | npt.NDArray[np.float64]:
        """Converts input particle mobility to particle size [nm]"""

        Zp = np.array(Zp) if isinstance(Zp, list) else Zp
        mu = self.mu_g()  # self.mu_g()

        # get approximate Cc from input Zp
        Cc_guess = self.Zp_to_Cc_approx(Zp, n_ch, self.P)

        # approximate Dp based on approximate Cc
        Dp_guess = n_ch * cns.e_c * Cc_guess / (3 * np.pi * mu * Zp)

        def func(x):
            return x * (3 * np.pi * mu * Zp) - n_ch * cns.e_c * self.Cc(x * 1e9)

        sol = fsolve(func, Dp_guess, xtol=xtol)  # this is a numpy array

        # print(f"{Dp_guess/sol=}=")

        return sol * 1e9 if np.size(sol) > 1 else sol.item() * 1e9

    def f_charge(
        self,
        Dp: float | list | npt.NDArray[np.float64],
        n_ch: int = 1,
        chrg_type: str = "radioactive",
    ) -> float | npt.NDArray[np.float64]:
        """Returns particle charging probability for radioactive (Wiedensohler, 1988)
        or Soft X-ray (Tigges, 2014) chargers. If chrg_type is "None",
        returns array of ones."""

        # if charger type is "None", return vector of ones
        if not chrg_type or "none" in chrg_type.lower():
            return np.ones_like(Dp)

        # is Soft X-Ray?
        is_SXR = "x" in chrg_type.lower()

        # Wiedensohler (radioactive) or Tigges (Soft X-Ray)
        if -2 <= n_ch <= +2:
            if is_SXR:
                return self.f_charge_Tigges(Dp, n_ch)
            else:
                return self.f_charge_Wiedensohler(Dp, n_ch)

        # 3 or more charges (both + and -) (Gunn, 1956)
        else:
            Zr = 0.957 if is_SXR else 0.875
            return self.f_charge_Gunn(Dp, n_ch, Zr)

    def f_charge_Wiedensohler(
        self, Dp: float | list | npt.NDArray[np.float64], n_ch: int = 1
    ) -> float | npt.NDArray[np.float64]:
        """Returns particle charging probability for radioactive chargers (Wiedensohler, 1988)"""

        # convert input to numpy datatypes
        n_ch = np.int16(n_ch)
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp

        # Must be 2 or fewer charges (both + and -)
        if not -2 <= n_ch <= +2:
            return np.full_like(Dp, np.nan)

        else:
            # fitting parameters Wiedensohler (1988), cols correspond to charge states -2 to +2
            alpha = np.array(cns.alpha_Wdnslr)

            # calculate charge probability
            n_rows = np.shape(alpha)[0]
            f_ch = 10 ** np.sum(
                np.log10(Dp).reshape(-1, 1) ** np.arange(n_rows) * alpha[:, n_ch + 2],
                axis=1,
            )

            return f_ch

    def f_charge_Tigges(
        self, Dp: float | list | npt.NDArray[np.float64], n_ch: int = 1
    ) -> float | npt.NDArray[np.float64]:
        """Returns particle charging probability for Soft X-Ray chargers (Tigges, 2014)"""

        # convert input to numpy datatypes
        n_ch = np.int16(n_ch)
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp

        # Must be 2 or fewer charges (both + and -)
        if not -2 <= n_ch <= +2:
            return np.full_like(Dp, np.nan)

        else:
            # fitting parameters Tigges (2014), cols correspond to charge states -2 to +2
            alpha = np.array(cns.alpha_SXR)

            # calculate charge probability
            n_rows = np.shape(alpha)[0]
            f_ch = 10 ** np.sum(
                np.log10(Dp).reshape(-1, 1) ** np.arange(n_rows) * alpha[:, n_ch + 2],
                axis=1,
            )

            return f_ch

    def f_charge_Gunn(
        self,
        Dp: float | list | npt.NDArray[np.float64],
        n_ch: int,
        Z_r: float = 0.875,
        is_mod: bool = False,
    ) -> float | npt.NDArray[np.float64]:

        # convert input to numpy datatypes
        n_ch = np.int16(n_ch)
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        Dp_m = Dp * 1e-9  # particle size in [m]

        # 3 or more charges (both + and -) (Gunn & Woessner, 1956)
        e_c = cns.e_c  # elementary charge
        e_0 = cns.e_0  # dielectric constant
        k_Bltz = cns.k_Bltz  # Boltzmann constant

        # correction multiplier "alpha" for <20 nm particles (Chen and Jiang, 2018)
        # note that in the alpha equations below "Dp" is in [nm]
        if is_mod == False:
            alpha = 1
        elif abs(n_ch) == 1:
            alpha = 0.9630 * np.exp(7.6019 / (Dp + 2.2476))
        elif abs(n_ch) == 2:
            alpha = 0.9826 + 0.9435 * np.exp(-0.0478 * Dp)
        else:
            alpha = 1

        s = 2 * np.pi * e_0 * alpha * Dp_m * k_Bltz * self.T_K / e_c**2
        F_exp = np.exp(-((n_ch - s * np.log(Z_r)) ** 2) / (2 * s))
        f_ch = 1 / np.sqrt(2 * np.pi * s) * F_exp

        return f_ch

    def get_GK_eta(
        self,
        Dp: float | list | npt.NDArray[np.float64],
        L_tube: float | list | npt.NDArray[np.float64],
        Q_lpm: float | list | npt.NDArray[np.float64],
    ) -> float | npt.NDArray[np.float64]:
        """Gormley-Kennedy (1949) - get particle transmission efficiency"""

        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        L_tube = np.array(L_tube) if isinstance(L_tube, list) else L_tube
        Q_lpm = np.array(Q_lpm) if isinstance(Q_lpm, list) else Q_lpm
        Dp_SI = Dp * 1e-9

        # Diffusion coefficient [m^2/s]
        Dc = cns.k_Bltz * self.T_K * self.Cc(Dp) / (3 * np.pi * self.mu_g() * Dp_SI)
        Q_SI = Q_lpm * 0.001 / 60  # flowrate [m^3/s]
        xi = Dc * (L_tube * np.pi / Q_SI)

        # ---  next lines calculate eta for xi<0.02 or xi>0.02 ---
        # xi<=0.02
        eta_xi_lt_p02 = 1 - 2.5638 * xi ** (2 / 3) + 1.2 * xi + 0.1767 * xi ** (4 / 3)
        # xi>0.02
        eta_xi_gt_p02 = (
            0.81905 * np.exp(-3.6568 * xi)
            + 0.09753 * np.exp(-22.305 * xi)
            + 0.0325 * np.exp(-56.961 * xi)
            + 0.01544 * np.exp(-107.62 * xi)
        )
        eta = eta_xi_lt_p02 * (xi <= 0.02) + eta_xi_gt_p02 * (xi > 0.02)

        return eta

    @staticmethod
    def get_dlogDp(
        Dp: list | npt.NDArray[np.float64], log_type: str = "log10"
    ) -> npt.NDArray[np.float64]:
        """Returns dlgoDp of input vector. log_type='log10' returns log base 10 results. Otherwise, any other input returns natural logarithm'"""

        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        dlogDp = np.ones_like(Dp)

        # find indices where input vector starts changing (i.e. effective hv ramp start / stop)
        idx_r0 = np.nanargmax(np.diff(Dp) != 0) + 1
        idx_r1 = len(Dp) - np.nanargmax(np.diff(np.flip(Dp)) != 0) - 1

        # all but ramp endpoints
        dlogDp[idx_r0 + 1 : idx_r1 - 1] = np.log10(
            np.sqrt(Dp[idx_r0 + 2 : idx_r1] / Dp[idx_r0 : idx_r1 - 2])
        )

        # ramp endpoints
        dlogDp[: idx_r0 + 1] = 2 * np.log10(
            np.sqrt(Dp[idx_r0] * Dp[idx_r0 + 1]) / Dp[idx_r0]
        )
        dlogDp[idx_r1 - 1 :] = 2 * np.log10(
            Dp[idx_r1] / np.sqrt(Dp[idx_r1] * Dp[idx_r1 - 1])
        )

        return (
            np.abs(dlogDp) if log_type == "log10" else np.abs(dlogDp) / np.log10(np.e)
        )

    @staticmethod
    def get_t_res_tube(
        ID: float = 0.00483, L: float = 0.1, Q_lpm: float = 0.3
    ) -> float:
        """calculate mean flow residence time in a tube"""
        A = np.pi * ID**2 / 4  # cross-section surface[m2]
        V = A * L  # tube volume [m3]
        Q_SI = Q_lpm * 0.001 / 60  # flow rate [m3/s]

        return V / Q_SI

    @staticmethod
    def cpc_eta_activation(
        x: float | list | npt.NDArray[np.float64], x50: float, x0: float, A: float = 1.0
    ) -> float | npt.NDArray[np.float64]:
        """Returns CPC activation efficiency according to Stolzenburg & McMurry (1991)
        formulation (ultrafine-CPC)"""
        x = np.array([x]).flatten()
        y = A * (1 - np.exp(-np.log(2) * (x - x0) / (x50 - x0)))
        y[y < 0] = 0

        return y

    @staticmethod
    def get_particle_area(Dp, N):
        """Returns particle surface area concentration of input size distribution."""
        S = N * np.pi * Dp**2
        return S

    @staticmethod
    def get_particle_volume(Dp, N):
        """Returns particle volume concentration of input size distribution."""
        V = N * np.pi / 6 * Dp**3
        return V
