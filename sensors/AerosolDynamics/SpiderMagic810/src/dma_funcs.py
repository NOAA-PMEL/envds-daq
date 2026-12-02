from src.aerosol_funcs import Aerosol

# from . import aerosol_constants as cns

import numpy as np
import numpy.typing as npt


class DMA(Aerosol):
    def __init__(
        self,
        T: float,
        P: float,
        gas: str,
        dma: dict,
        Qsh: float,
        Qa: float,
        delta: float = 0,
    ):
        super().__init__(T, P, gas)
        self.Qsh = Qsh
        self.Qa = Qa
        self.R = Qsh / Qa if Qa > 0 else np.nan
        self.delta = delta
        self.dma = dma

        # get dictionary with DMA geometry type & dimensions
        self.get_dma_info()

        # get DMA geometry multiplier for mobility calculations
        self.get_DMA_G_f()

    def get_dma_info(self):
        if isinstance(self.dma, dict):
            self.d_dma = self.dma
        else:
            input_str = input("Provide DMA info: B, R2, R1, geometry type --> ")
            input_str = input_str.split(",")
            self.d_dma = dict(
                B=float(input_str[0]),
                R2=float(input_str[1]),
                R1=float(input_str[2]),
                geom=input_str[3],
            )
            print("\nusing DMA properties -->", self.d_dma, "\n")

    def get_DMA_G_f(self):
        """DMA geometric factor for mobility calculations"""
        r1, r2, b = (self.d_dma[k] for k in ["R1", "R2", "B"])
        if self.d_dma["geom"] == "radial":
            self.G_f = b / (np.pi * (r2**2 - r1**2))
        else:
            self.G_f = np.log(r2 / r1) / (2 * np.pi * b)

    def get_DMA_t_gas(self) -> float:
        """Returns DMA mean gas residence time [s]"""
        r1, r2, b = (self.d_dma[k] for k in ["R1", "R2", "B"])
        tg = np.pi * (r2**2 - r1**2) * b / ((self.Qa + self.Qsh) * 0.001 / 60)

        return tg

    def V_to_Zp(
        self, V: float | list | npt.NDArray[np.float64], f_cal: float = 1.0
    ) -> float | npt.NDArray[np.float64]:
        """Returns particle mobility classified at input voltage and sheath flowrate [L/min]
        f_cal: DMA sizing correction factor"""
        Qsh_SI = self.Qsh / 60_000
        V = np.array(V) if isinstance(V, list) else V
        Zp = Qsh_SI / V * self.G_f * f_cal

        return Zp

    def Zp_to_V(
        self, Zp: float | list | npt.NDArray[np.float64], f_cal: float = 1.0
    ) -> float | npt.NDArray[np.float64]:
        """Returns DMA Voltage to classify input particle mobility [m^2/Vs] at input sheath flowrate [L/min]
        f_cal: DMA sizing correction factor"""
        Qsh_SI = self.Qsh / 60_000
        Zp = np.array(Zp) if isinstance(Zp, list) else Zp
        V = Qsh_SI / Zp * self.G_f * f_cal

        return V

    def Dp_to_V(
        self, Dp: float | list | npt.NDArray[np.float64], f_cal: float = 1.0
    ) -> float | npt.NDArray[np.float64]:
        """Returns Spider DMA Voltage (V*) to classify the input Dp [nm] at the input sheath flow rate  [lpm]
        f_cal: DMA sizing correction factor"""
        Dp = np.array(Dp) if isinstance(Dp, list) else Dp
        Zp = self.Dp_to_Zp(Dp)
        V = self.Zp_to_V(Zp, f_cal)

        return V

    def V_to_Dp(
        self, V: float | list | npt.NDArray[np.float64], f_cal: float = 1.0
    ) -> float | npt.NDArray[np.float64]:
        """Returns particle size, Dp* [nm], classified by the Spider DMA at input Voltage and sheath flow rate [lpm]
        f_cal: DMA sizing correction factor"""

        V = np.array(V) if isinstance(V, list) else V
        Z = self.V_to_Zp(V, f_cal)
        Dp = self.Zp_to_Dp(Z)

        return Dp

    def get_f_HV_scan(
        self, tau: float | list | npt.NDArray[np.float64], t_delay: float
    ) -> float | npt.NDArray[np.float64]:
        """Returns multiplier to convert set HV to mean HV over scan. tau must have +/- sign!"""
        tau = np.array(tau) if isinstance(tau, list) else tau

        # gas residence time in Spider classifier
        t_gas = self.get_DMA_t_gas()

        # calculate multiplier to convert set HV to mean HV over the scan
        f_hv = (tau / t_gas * (1 - np.exp(-t_gas / tau))) * np.exp(-t_delay / tau)

        return f_hv  # if np.size(f_hv) > 1 else f_hv[0]

    def get_t_delay(
        self,
        V_plumb_cc: float = 3.500,
        f_delay: float = 1.0,
        Qcpc_lpm: float | None = None,
        f_Q_split: float = 0.75,
    ) -> float:
        """Returns delay time from Spider out to CPC detection
        based on input plumbing volume in [cm^3]"""

        if self.Qa == 0:
            return 0

        elif Qcpc_lpm:
            V_plumb_cpc = V_plumb_cc * f_Q_split
            V_plumb_dma = V_plumb_cc * (1 - f_Q_split)

            Qcpc_cc_per_s = Qcpc_lpm * 1000 / 60
            Qdma_cc_per_s = self.Qa * 1000 / 60

            t_del_cpc = V_plumb_cpc / Qcpc_cc_per_s
            t_del_dma = V_plumb_dma / Qdma_cc_per_s

            t_del = t_del_cpc + t_del_dma

        else:
            Q_cc_per_s = self.Qa * 1000 / 60
            t_del = V_plumb_cc / Q_cc_per_s

        return t_del * f_delay

    @staticmethod
    def get_mean_hv_step_data(
        arr: npt.NDArray, rows_to_skip: int = 6, sort_by: int = 0
    ) -> npt.NDArray:
        """input variable 'arr' is numpy array with [[HV], [ncc], [cnts]] stepping mode data.
        Returns array of the unique "stepping" values of the desired reference row in data ('sort_by'),
        and the mean values of the rest rows within the 'stepping' intervals.
        'rows_to_skip' is used to exclude rows in the beginning of each step from averaging.
        """

        ### remove rows at each HV step start to account for CPC response
        # indices at HV step changes
        idx_new_hv_step = np.argwhere(np.diff(arr[sort_by]) != 0) + 1
        # indices to remove
        idx_filt_out = (idx_new_hv_step + np.arange(rows_to_skip)).flatten()
        # limit to range of data
        idx_filt_out = np.clip(idx_filt_out, 0, arr[0].size - 1)

        # add indices of first step
        idx_filt_out = np.hstack([np.arange(rows_to_skip), idx_filt_out])

        # make mask to filter-out indices
        mask = np.ones(arr[0].size, dtype=bool)
        mask[idx_filt_out] = False
        arr_filt = arr[:, mask]

        # sort array by HV values
        arr_filt_sorted = arr_filt.T[abs(arr_filt[sort_by]).argsort()].T

        # assign integer indices to each unique HV step, and get the total
        # number of occurrences for each step
        steps_unq, idx, occur_counts = np.unique(
            arr_filt_sorted[sort_by], return_inverse=True, return_counts=True
        )

        # initialize numpy array to store data
        result = np.zeros(shape=(np.shape(arr)[0], len(steps_unq)))

        # loop over columns to average data
        for i, ele in enumerate(arr_filt_sorted):
            if i == sort_by:
                result[i] = steps_unq
            else:
                # sum of element (ncc or cnts) per unique step
                sum_data = np.bincount(idx, weights=ele)

                # get mean of element (ncc or cnts) per unique step
                mean_data = sum_data / occur_counts

                # add vector to numpy array
                result[i] = mean_data

        return result

    def get_a_star(self, Dp: float | npt.NDArray[np.float64]) -> np.ndarray:

        if isinstance(Dp, np.ndarray):
            Dp0 = min(Dp) * 0.9
            Dp1 = max(Dp) * 1.1
            n = 500
        else:
            Dp0 = Dp * 0.9
            Dp1 = Dp * 1.1
            n = 20

        Dp_vec = np.geomspace(Dp0, Dp1, n)
        Zp_vec = self.Dp_to_Zp(Dp_vec)

        dlnDp = np.gradient(np.log(Dp_vec))
        dlnZp = np.gradient(np.log(Zp_vec))
        a_star = -dlnZp / dlnDp

        return np.interp(Dp, Dp_vec, a_star)
