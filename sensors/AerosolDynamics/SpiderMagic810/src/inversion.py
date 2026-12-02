import numpy as np
from scipy.signal import savgol_filter
from scipy.optimize import curve_fit
from scipy import stats

# dma & aerosol functions
from src.dma_funcs import DMA


class Inversion:

    def __init__(
        self,
        data,
        Dp_vec,
        d_info_prev,
        delta=0,
        d_dma={"R2": 0.0450, "R1": 0.0024, "B": 0.005, "type": "radial"},
        gas="air",
        impactor="None",
        chrg_type="radioactive",
        max_part_charges=3,
        f_sm=-1,
        is_diff_corr=True,
        use_set_hv=False,
        is_extrap_data=True,
        f_cal=1.0,
        V_plumb=2.8,
        L_eqv_dma=2.0,
        args_eta_cpc=[4.1, 3.6, 1.0, 0.25],  # [D50, D0, eta, Leff]
        L_eqv_charger=0.25,
    ):
        # get scan params and conditions
        self.data = data
        self.Dp_vec = Dp_vec
        self.d_info_prev = d_info_prev
        self.T_degC = self.data["T"]
        self.P_kPa = self.data["P"] * 0.1
        self.Qsh = self.data["Qsh"] * 0.001
        self.Qa = self.data["Qa"] * 0.001
        self.Qcpc = self.data["Qcpc"] * 0.001
        self.beta = self.Qa / self.Qsh
        self.delta = delta
        self.d_dma = d_dma
        self.gas = gas
        self.impactor = impactor
        self.chrg_type = chrg_type
        self.max_part_charges = max_part_charges
        self.f_sm = f_sm
        self.is_diff_corr = is_diff_corr
        self.use_set_hv = use_set_hv

        self.is_extrap_data = is_extrap_data
        self.f_cal = f_cal
        self.V_plumb = V_plumb
        self.L_eqv_dma = L_eqv_dma
        self.args_eta_cpc = args_eta_cpc
        self.L_eqv_charger = L_eqv_charger

        # get scan info
        self._get_scan_settings_info()

        # make spider DMA instance
        self.spider = DMA(
            self.T_degC,
            self.P_kPa,
            self.gas,
            self.d_dma,
            self.Qsh,
            self.Qa,
        )

        # check if there are new T,P or Q conditions
        self._is_new_T_P_Qa()

        # get Zp and Dp_m arrays
        self._get_Zp_and_Dp_m_arrays()

        # dlogDp (mean value - using log-spaced output Dp)
        self.dlogDp_const = DMA.get_dlogDp(self.Dp_vec).mean()

    def _is_new_T_P_Qa(self):

        if not self.d_info_prev:
            self.d_info_prev = {}
            self.d_info_prev["inv_mlt"] = {}

        if not self.d_info_prev["inv_mlt"]:
            self.is_new_T_P = True
            self.is_new_Qa = True

        else:
            delta_T = round(abs(self.T_degC - self.d_info_prev["inv_mlt"]["T"]), 2)
            delta_P = round(abs(self.P_kPa - self.d_info_prev["inv_mlt"]["P"]), 2)
            delta_Qa = round(abs(self.Qa - self.d_info_prev["inv_mlt"]["Qa"]), 3)

            # temperature and pressure conditions
            self.is_new_T_P = True if (delta_T > 1.5 or delta_P > 0.5) else False
            # aerosol flow
            try:
                # 'new' if more than 1% change
                self.is_new_Qa = False if (delta_Qa / self.Qa) < (1.0 / 100) else True
            except:
                self.is_new_Qa = True

        if self.is_new_T_P:
            self.d_info_prev["inv_mlt"]["T"] = self.T_degC
            self.d_info_prev["inv_mlt"]["P"] = self.P_kPa

        if self.is_new_Qa:
            self.d_info_prev["inv_mlt"]["Qa"] = self.Qa

    def _get_scan_settings_info(self):

        # get scan info
        self.scan_mode = self.data["scan_settings"]["mode"]
        self.V_min = self.data["scan_settings"]["Vmin"]
        self.V_max = self.data["scan_settings"]["Vmax"]
        self.f_Hz = self.data["scan_settings"]["f_Hz"]

    def _get_mean_hv_ncc(self):
        hv_set_abs = np.abs(self.data["hv_set"])
        hv_read_abs = np.abs(self.data["hv_read"])
        ncc = np.array(self.data["ncc"])

        t_d = self.spider.get_t_delay(
            V_plumb_cc=self.V_plumb,
            f_delay=1.0,
            Qcpc_lpm=self.Qcpc,
            # f_Q_split=self.f_Q_split,
        )

        # skipping 1st and last elements
        hv_set_lims = (np.min(hv_set_abs[1:-1]), np.max(hv_set_abs[1:-1]))
        hv_read_lims = (np.min(hv_read_abs[1:-1]), np.max(hv_read_abs[1:-1]))

        # get counts corresponding to ncc
        cc_per_s = self.data["Qcpc"] / 60
        cnts = (ncc * cc_per_s / self.f_Hz).astype(int)

        if "scan" in self.scan_mode:
            tau_abs = self.data["scan_settings"]["tau"]
            tau = tau_abs if self.data["is_up"] else -tau_abs

            # find index where ramp ends and "extend" values
            # as if there was no HV limit (max or min)
            idx_ramp_end = np.nanargmax(hv_set_abs == hv_set_abs[-1])
            HV_set_end = hv_set_abs[idx_ramp_end]
            HV_read_end = hv_read_abs[idx_ramp_end]
            bins_to_extend = len(hv_set_abs[idx_ramp_end:])
            t_scan_end = np.arange(bins_to_extend) / self.f_Hz
            hv_set_abs[idx_ramp_end:] = HV_set_end * np.exp(t_scan_end / tau)
            hv_read_abs[idx_ramp_end:] = HV_read_end * np.exp(t_scan_end / tau)

            # apply scanning HV correction
            f_hv = self.spider.get_f_HV_scan(tau, t_d)
            hv_set_mean = np.clip(f_hv * hv_set_abs, *hv_set_lims).round(3)
            hv_read_mean = np.clip(f_hv * hv_read_abs, *hv_read_lims).round(3)

            # print(f"{hv_set_abs=}")
            # print(f"{hv_set_mean=}\n")

            # make numpy array with HV and Ncc columns and sort by HV set
            self.HV_Ncc_cnts_arr = np.vstack([hv_set_mean, hv_read_mean, ncc, cnts]).T
            idx_sort = self.HV_Ncc_cnts_arr[:, 0].argsort()
            self.HV_Ncc_cnts_arr = self.HV_Ncc_cnts_arr[idx_sort]

            # --- detect duplicate hv steps and replace with mean values ---

            # first index of changing hv
            idx1 = np.nanargmax(np.diff(self.HV_Ncc_cnts_arr[:, 0]) != 0)
            # first index of steady-state hv
            idx2 = np.nanargmax(np.diff(self.HV_Ncc_cnts_arr[:, 0]) == 0)

            if idx1 > idx2:  # duplicate hv steps at the beginning of the ramp
                self.HV_Ncc_cnts_arr[: idx1 + 1, 1:] = np.nanmean(
                    self.HV_Ncc_cnts_arr[: idx1 + 1, 1:], axis=0
                )
                self.HV_Ncc_cnts_arr = self.HV_Ncc_cnts_arr[idx1:, :]
            else:  # duplicate hv steps at the end of the ramp
                self.HV_Ncc_cnts_arr[idx2:, 1:] = np.nanmean(
                    self.HV_Ncc_cnts_arr[idx2:, 1:], axis=0
                )
                self.HV_Ncc_cnts_arr = self.HV_Ncc_cnts_arr[: idx2 + 1, :]

        # stepping mode
        else:
            # shift ncc starting index to account for plumbing time delay
            # from spider out to cpc detection point
            rows_to_shift = int(t_d * self.f_Hz)

            # calculate how many rows to remove at the beginning of each step
            # duration of each hv step in [s]
            self.secs_per_step = self.data["scan_settings"]["secs_per_step"]
            self.rows_per_step = self.secs_per_step * self.f_Hz

            # no of rows will be equivalent to 1.5 x the gas residence time within
            # the spider classifier, limited to max of 50% of step rows
            t_spdr_gas = self.spider.get_DMA_t_gas()
            self.rows_to_skip = round(1.5 * t_spdr_gas * self.f_Hz)
            self.rows_to_skip = np.clip(
                self.rows_to_skip, 0, round(0.5 * self.rows_per_step)
            )

            # index of first voltage step change
            idx_first_step = np.argmax(np.diff(hv_set_abs) != 0) + 1

            # skip any additional "delay" hv rows at the beginning of the ramp
            idx_0 = np.max([0, idx_first_step - self.rows_per_step]).astype(int)

            # make numpy array with HV ncc, cnts
            ncc_sliced = ncc[idx_0 + rows_to_shift :]
            cnts_sliced = cnts[idx_0 + rows_to_shift :]
            idx_max = len(ncc_sliced) + idx_0
            hv_set_abs_sliced = hv_set_abs[idx_0:idx_max]
            hv_read_abs_sliced = hv_read_abs[idx_0:idx_max]

            arr = np.stack(
                [hv_set_abs_sliced, hv_read_abs_sliced, ncc_sliced, cnts_sliced]
            )

            # get mean values over each unique voltage step
            arr_mean = self.spider.get_mean_hv_step_data(
                arr, self.rows_to_skip, sort_by=0
            )
            hv_set_mean = np.clip(arr_mean[0], *hv_set_lims)
            hv_read_mean = np.clip(arr_mean[1], *hv_read_lims)
            ncc_mean = arr_mean[2]
            cnts_mean = arr_mean[3]

            # make numpy array with HV and Ncc columns (it is already sorted by HV set)
            self.HV_Ncc_cnts_arr = np.vstack(
                [hv_set_mean, hv_read_mean, ncc_mean, cnts_mean]
            ).T

        if not self.use_set_hv:
            # sort by HV read ("col 1")
            idx_sort = self.HV_Ncc_cnts_arr[:, 1].argsort()
            self.HV_Ncc_cnts_arr = self.HV_Ncc_cnts_arr[idx_sort]

    def _bin_raw_data(self):
        # convert HV to Dp
        idx_hv = 0 if self.use_set_hv else 1
        self.Dp_raw = self.spider.V_to_Dp(self.HV_Ncc_cnts_arr[:, idx_hv], self.f_cal)
        # raw number conc. data
        self.R_raw = self.HV_Ncc_cnts_arr[:, 2]

        if np.all(self.R_raw == 0):
            self.R_binned = np.zeros_like(self.Dp_vec)
            self.R_binned_sm = np.zeros_like(self.Dp_vec)

        else:

            # ====================================================================
            # ================== Bin raw data to output Dp vec  ==================
            # ====================================================================

            # output size vector
            x = self.Dp_vec.copy()
            xp = self.Dp_raw.copy()
            yp = self.R_raw.copy()

            # generate bin edges
            tau_x = 1 / np.log10(x[1] / x[0])
            be_0 = 2 * x[0] / (1 + 10 ** (1 / tau_x))
            arr_rng = np.arange(0, len(x) + 1)
            bin_edges = be_0 * 10 ** (arr_rng / tau_x)

            self.R_binned, _, _ = stats.binned_statistic(
                xp,
                yp,
                statistic=np.nanmean,
                bins=bin_edges,
            )

            # if nan channels interpolate with adjacent values
            nan_mask = np.isnan(self.R_binned)
            if nan_mask.any():
                self.R_binned[nan_mask] = np.interp(
                    np.where(nan_mask)[0],
                    np.where(~nan_mask)[0],
                    self.R_binned[~nan_mask],
                )

            # find extended points that are more than 5% off from xp limits and set to nan
            r_tol = 0.05
            is_not_close_left = (x < xp[0]) & (np.abs((x - xp[0]) / xp[0]) > r_tol)
            is_not_close_right = (x > xp[-1]) & (np.abs((x - xp[-1]) / xp[-1]) > r_tol)
            self.R_binned[is_not_close_left | is_not_close_right] = np.nan

            #  ---------------- Smooth "R binned" array ---------------------
            if self.f_sm == 0:
                self.R_binned_sm = np.full_like(xp, np.nan)
                self.f_smooth = 0

            else:
                # Savitzky-Golay smoothing
                if self.f_sm == -1:
                    # calculate f_sm based on scan counts and Poisson statistics
                    err_thresh = 0.08
                    cnts_thresh = 1 / err_thresh**2
                    cnts_arr = self.HV_Ncc_cnts_arr[:, 3]
                    self.cnts_median = np.nanmedian(cnts_arr).astype(int)

                    if self.scan_mode == "step":
                        f_avg = self.rows_per_step - self.rows_to_skip
                    else:
                        f_avg = 1.0

                    if self.cnts_median == 0:
                        n_win = 0
                    else:
                        cnts_per_bin = self.cnts_median * (len(xp) / len(x)) * f_avg
                        n_win = np.ceil(cnts_thresh / cnts_per_bin).astype(int)
                        f_max = 0.15

                else:
                    # use fixed f_sm
                    n_win = int(self.f_sm * len(xp))
                    f_max = 0.020

                if n_win > 1:
                    n_max = max([4, len(xp) * f_max])
                    w_len = np.clip(n_win, 2, n_max).astype(int)
                    self.f_smooth = round(w_len / len(xp), 3)
                    # print(f"{n_win=}, {w_len=} {len(xp)=} {self.f_smooth=:.1%}")

                    # apply filter
                    yp_sm = self._apply_sav_golay_smooth(
                        self.R_raw, window_length=w_len
                    )

                    self.R_binned_sm, _, _ = stats.binned_statistic(
                        xp,
                        yp_sm,
                        statistic=np.nanmean,
                        bins=bin_edges,
                    )
                    # handle potential nan values
                    nan_mask_sm = np.isnan(self.R_binned_sm)
                    if nan_mask_sm.any():
                        self.R_binned_sm[nan_mask_sm] = np.interp(
                            np.where(nan_mask_sm)[0],
                            np.where(~nan_mask_sm)[0],
                            self.R_binned_sm[~nan_mask_sm],
                        )
                    self.R_binned_sm[is_not_close_left | is_not_close_right] = np.nan

                else:
                    self.R_binned_sm = self.R_binned.copy()
                    self.f_smooth = 0

    def _get_Zp_and_Dp_m_arrays(self):

        # get new Zr and Dp_m arrays if new T or P conditions
        if self.is_new_T_P:

            # ----------------- extended size vector ----------------
            n_bins = len(self.Dp_vec)
            tau_dp = (n_bins - 1) / np.log(self.Dp_vec[-1] / self.Dp_vec[0])
            # f_dp_max_ext = 3.5  # Dp_max_ext / Dp_max - factor to extend max size

            # number of multiple charges to extend Dp vector
            n_mlt_ch_ext = max([1.5, self.max_part_charges])
            # Corresponding voltage and Dp at charge multiple above
            V_mlt = self.V_max * n_mlt_ch_ext
            Dp_x = self.spider.V_to_Dp(V_mlt)
            f_dp_max_ext = Dp_x / self.Dp_vec[-1]  # factor to extend max size

            n_ext = (
                int(np.log(f_dp_max_ext) * tau_dp) + 1
            )  # steps required for extension
            self.Dp_vec_ext = self.Dp_vec[0] * np.exp(
                np.arange(n_bins + n_ext) / tau_dp
            )
            # mobility vector corresponding to reference Dp vector
            self.Zp_vec_ext = self.spider.Dp_to_Zp(self.Dp_vec_ext, n_ch=1)

            # Dp arrays for each n_ch
            self.d_Dp_m_ext = {}

            for n_ch in range(1, self.max_part_charges + 1):
                # Particle size corresponding to scanning mobility & number of charges
                if n_ch == 1:
                    Dp_m_ext = self.Dp_vec_ext.copy()
                else:
                    Dp_m_ext = self.spider.Zp_to_Dp(self.Zp_vec_ext, n_ch=n_ch)

                # add to dictionary
                self.d_Dp_m_ext[f"n={n_ch}"] = Dp_m_ext

            # store above in dictionary
            self.d_info_prev["inv_mlt"]["Dp_m_ext"] = {
                k: v for (k, v) in self.d_Dp_m_ext.items()
            }
            self.d_info_prev["inv_mlt"]["Zp_vec_ext"] = self.Zp_vec_ext

        else:
            self.Zp_vec_ext = self.d_info_prev["inv_mlt"]["Zp_vec_ext"].copy()
            self.d_Dp_m_ext = {
                k: v for (k, v) in self.d_info_prev["inv_mlt"]["Dp_m_ext"].items()
            }
            self.Dp_vec_ext = self.d_info_prev["inv_mlt"]["Dp_m_ext"]["n=1"].copy()

    def _get_inversion_multipliers(self):

        if self.Qsh == 0 or self.Qa == 0:
            self.d_info_prev["inv_mlt"] = {}
            return None

        # initialize dictionary
        self.d_inv_multipliers = {}

        # get previous multiplier dictionary (or make empty if not exists)
        try:
            d_mlt_prev = self.d_info_prev["inv_mlt"]["d_inv_multipliers"]
        except:
            d_mlt_prev = {
                f"n={n_ch}": {} for n_ch in range(1, self.max_part_charges + 1)
            }

        # # if not previous scans dict make new one
        for n_ch in range(1, self.max_part_charges + 1):
            # Particle size corresponding to scanning mobility & number of charges
            Dp_m_ext = self.d_Dp_m_ext[f"n={n_ch}"].copy()

            # ===================== Transmission efficiency =====================

            # ----------------------------- Spider -----------------------------
            if self.is_diff_corr == False:
                eta_spider_ext = np.ones_like(Dp_m_ext)

            elif self.is_new_T_P or self.is_new_Qa:
                kwargs_eta_spdr = dict(L_tube=self.L_eqv_dma, Q_lpm=self.spider.Qa)
                eta_spider_ext = self.spider.get_GK_eta(Dp_m_ext, **kwargs_eta_spdr)

                # update "prev" dictionary
                d_mlt_prev[f"n={n_ch}"]["eta_spider_ext"] = eta_spider_ext.copy()
            else:
                eta_spider_ext = d_mlt_prev[f"n={n_ch}"]["eta_spider_ext"].copy()

            # -----------------------------  CPC -----------------------------
            if self.is_new_T_P or self.is_new_Qa:

                eta_act = DMA.cpc_eta_activation(Dp_m_ext, *self.args_eta_cpc[:3])
                if len(self.args_eta_cpc) > 3:
                    Lcpc = self.args_eta_cpc[3]
                    eta_GK = self.spider.get_GK_eta(Dp_m_ext, Lcpc, self.Qcpc)
                else:
                    eta_GK = 1.0

                eta_cpc_ext = eta_act * eta_GK

                # update "prev" dictionary
                d_mlt_prev[f"n={n_ch}"]["eta_cpc_ext"] = eta_cpc_ext.copy()

            else:
                eta_cpc_ext = d_mlt_prev[f"n={n_ch}"]["eta_cpc_ext"].copy()

            # ------------------------- Charger -------------------------
            if self.is_diff_corr == False:
                eta_charger_ext = np.ones_like(Dp_m_ext)

            elif self.is_new_T_P or self.is_new_Qa:
                kwargs_eta_chrg = dict(L_tube=self.L_eqv_charger, Q_lpm=self.spider.Qa)
                eta_charger_ext = self.spider.get_GK_eta(Dp_m_ext, **kwargs_eta_chrg)

                # update "prev" dictionary
                d_mlt_prev[f"n={n_ch}"]["eta_charger_ext"] = eta_charger_ext.copy()
            else:
                eta_charger_ext = d_mlt_prev[f"n={n_ch}"]["eta_charger_ext"].copy()

            # Charger & Spider & CPC
            eta_ext = eta_charger_ext * eta_spider_ext * eta_cpc_ext

            # =========================== a_star ===========================
            if self.is_new_T_P:
                a_star_ext = self.spider.get_a_star(Dp_m_ext)

                # update "prev" dictionary
                d_mlt_prev[f"n={n_ch}"]["a_star_ext"] = a_star_ext.copy()

            else:
                a_star_ext = d_mlt_prev[f"n={n_ch}"]["a_star_ext"].copy()

            # ===================== charge probability =====================

            if self.chrg_type.lower() == "none":
                f_ch_ext = np.ones_like(Dp_m_ext)
            else:
                pm = +1 if self.data["is_neg_HV"] else -1  # charge +/- sign
                kwargs_chrg = dict(n_ch=pm * n_ch, chrg_type=self.chrg_type)
                f_ch_ext = self.spider.f_charge(Dp_m_ext, **kwargs_chrg)

            # ==================== inversion multiplier =====================
            mltp_ext = a_star_ext / (
                np.log10(np.e) * f_ch_ext * eta_ext * self.beta * (1 - self.delta)
            )

            # pack above to dictionary
            d = dict(
                Dp_m_ext=Dp_m_ext,
                eta_spider_ext=eta_spider_ext,
                eta_cpc_ext=eta_cpc_ext,
                eta_charger_ext=eta_charger_ext,
                a_star_ext=a_star_ext,
                f_ch_ext=f_ch_ext,
                mltp_ext=mltp_ext,
            )

            # store in dictionary of dictionaries
            self.d_inv_multipliers[f"n={n_ch}"] = d

        self.d_info_prev["inv_mlt"]["d_inv_multipliers"] = {
            k: v for (k, v) in self.d_inv_multipliers.items()
        }

    def _invert_raw_data(self):
        ## if all zeros-->
        if np.all(self.R_raw == 0):
            # dN_dlogDp_raw = np.zeros_like(self.self.R_raw)
            self.R_arr = np.zeros_like(self.Dp_vec)
            self.dN_dlogDp_arr = np.zeros_like(self.Dp_vec)
            self.is_mult_charge_corr = False
            self.f_smooth = 0
            self.mlt_sngl_out = None

        else:
            try:
                # ============================================================================
                #  -----  Step 1 - Calculate single-charge size distribution (dN/dlogDp)  ----
                # ============================================================================

                # multiplier for single-charge approximate inversion
                l_max = len(self.Dp_vec)
                self.mlt_sngl_out = self.d_inv_multipliers["n=1"]["mltp_ext"][:l_max]

                if self.f_sm != 0:
                    self.R_to_invert = self.R_binned_sm.copy()
                else:
                    self.R_to_invert = self.R_binned.copy()

                # apply inversion multiplier and get dN/dlogDp data
                self.dN_dlogDp_sngl = self.R_to_invert * self.mlt_sngl_out

                # this is the non-smoothed array with #/cc data
                self.R_arr = np.array(self.R_binned, copy=True)

                # ============================================================================
                # ----------------  Step 2: Apply multiple charge correction  ----------------
                # ============================================================================

                ### apply multiple charge correction ###
                if self.max_part_charges > 1:
                    self.apply_multiple_charge_correction()
                    self.is_mult_charge_corr = True
                else:
                    self.dN_dlogDp_arr = np.array(self.dN_dlogDp_sngl, copy=True)
                    self.is_mult_charge_corr = False

                # --------------------- apply dilution factor if Qext ---------------------------
                try:
                    # print(f"{self.Qa=} {self.Qcpc=} {f_dil=:.3f}")
                    if self.Qcpc > self.Qa:
                        f_dil = self.Qcpc / self.Qa
                        self.dN_dlogDp_arr *= f_dil

                except Exception as e:
                    pass

            except Exception as e:
                self.dN_dlogDp_arr = np.full(len(self.Dp_vec), np.nan)
                self.R_arr = np.full(len(self.Dp_vec), np.nan)
                self.dlogDp_const = np.nan
                print(e, "\n")

    @staticmethod
    def _apply_sav_golay_smooth(
        data: np.array,
        window_length: int = 3,
        positive_only: bool = True,
        axis: int = -1,
    ) -> np.array:

        # if all zeros return input array
        if not np.any(data):
            return data

        else:
            # initialize smooth array
            Y_sm = np.array(data, copy=True)

            # rows where all elements are np.nan
            is_Y_NaN = np.isnan(data).all(axis=axis)

            if len(Y_sm.shape) == 1 and not is_Y_NaN:
                Y_sm = savgol_filter(
                    data, window_length=window_length, polyorder=1, axis=axis
                )
            else:
                # smooth only rows without all nan values
                Y_sm[~is_Y_NaN] = savgol_filter(
                    data[~is_Y_NaN], window_length=window_length, polyorder=1, axis=axis
                )

            # remove negative values
            if positive_only:
                Y_sm[Y_sm < 0] = 0

            return Y_sm

    @staticmethod
    def _extend_data_fit_func(
        x: np.array,
        tau: float,
        y0: float,
        t0: float,
    ):
        t = np.arange(len(x)) + t0
        return y0 * np.exp(t / tau)

    def apply_multiple_charge_correction(self):
        """Calculate multiple charge contribution assuming the
        largest bin contains only singly-charged particles"""

        # ============================================================================
        # Hoppel multiple charge correction (https://doi.org/10.1016/0021-8502(78)90062-9)
        # see also He, M. and Dhaniyala, S., JAS (2013) http://dx.doi.org/10.1016/j.jaerosci.2013.03.007
        # ============================================================================

        # ---------------------------------------------------------------------------------
        # -----------  Extrapolate raw counts using exponential decay fit -----------------
        # ---------------------------------------------------------------------------------

        # initialize temporary and smooth response vectors to estimate multiple charge particle number
        # if self.f_smooth == 0:
        n_bins = len(self.Dp_vec)
        w = int(0.1 * n_bins) if n_bins > 40 else 3
        R_arr_temp_sm = self._apply_sav_golay_smooth(self.R_arr.copy(), window_length=w)

        # initialize extended R arrays
        R_arr_temp_sm_ext = np.zeros_like(self.Dp_vec_ext)
        i_max = len(self.Dp_vec)
        R_arr_temp_sm_ext[:i_max] = R_arr_temp_sm.copy()

        R_to_invert_ext = np.zeros_like(R_arr_temp_sm_ext)
        R_to_invert_ext[:i_max] = self.R_to_invert.copy()

        # Extended Dp vector inversion multipliers
        mtlp_ext = self.d_inv_multipliers["n=1"]["mltp_ext"]

        # initialize extended dN/dlogDp array
        dN_dlogDp_arr_ext = np.zeros_like(R_to_invert_ext)

        # fill with uncorrected dN/dlogDp data (up to Dp_out bins length)
        dN_dlogDp_arr_ext[:i_max] = self.R_to_invert * mtlp_ext[:i_max]

        ## -------------- prepare for exponential decay fit

        if self.is_extrap_data and n_bins > 15:
            # number of data points to use for fitting
            n_pts = 7 if n_bins > 40 else 3

            # get x & y data
            xp = self.Dp_vec[-n_pts:]
            yp = R_arr_temp_sm[-n_pts:]

            # fit parameters
            tau_x_data = n_pts / np.log(xp[-1] / xp[0])
            dp_fit = self.Dp_vec_ext[i_max - n_pts :].copy()
            tau_x_fit = len(dp_fit) / np.log(dp_fit[-1] / dp_fit[0])

            # fit straight line to data
            m, b = np.polyfit(xp, yp, 1)

            # estimate zero-crossing on x-axis (Dp @ N=0)
            y_zero_est = np.full_like(m, np.nan)
            y_zero_est[m != 0] = -b[m != 0] / m[m != 0]

            # conditions to fit data
            is_fit = (
                (yp[0] > 3)  # first point must be at least 3 #/cc
                & (yp[-1] > 2)  # last point must have at least 2 #/cc
                & (y_zero_est > xp[-1] * 1.02)  # zero-crossing larger than last bin
                & (y_zero_est < xp[-1] * 3.50)  # and smaller than 3.5x of that
                & (np.any(yp))  # must have at least some non-zero elements
            )

            if is_fit:
                tau_y_data = n_pts / np.log(yp[-1] / yp[0])
                tau_y_fit = tau_y_data * tau_x_fit / tau_x_data
                n_ref = int(n_pts / 2) + 1  # point to match data
                y_ref = yp[n_ref]
                t0 = -np.log(xp[n_ref] / dp_fit[0]) * tau_x_fit
                p0 = tau_y_fit
                bounds = (1.10 * tau_y_fit, 0.90 * tau_y_fit)
                popt, _ = curve_fit(
                    lambda x, tau: self._extend_data_fit_func(x, tau, y_ref, t0),
                    xp,
                    yp,
                    p0=p0,
                    bounds=bounds,
                )
                # print(self.R_arr[i, -1], "OK")

                # add extrapolated values to dN/dlogDp
                f_params = [*popt, y_ref, t0]
                R_new = self._extend_data_fit_func(dp_fit, *f_params)[n_pts:]
                R_to_invert_ext[i_max:] = R_new
                dN_dlogDp_arr_ext[i_max:] = R_new * mtlp_ext[i_max:]

        ## ---------------------------------------------------------------------------------
        ## ------------------------   Multiple charge correction   -------------------------
        ## ---------------------------------------------------------------------------------

        # temporary array with dN/dlogDp data (will be updated in loop below)
        w = int(0.1 * n_bins) if n_bins > 40 else 3
        if self.is_extrap_data:
            arr_temp = self._apply_sav_golay_smooth(
                dN_dlogDp_arr_ext.copy(), window_length=w
            )
        else:
            arr_temp = np.zeros_like(dN_dlogDp_arr_ext)
            arr_temp[:i_max] = self._apply_sav_golay_smooth(
                dN_dlogDp_arr_ext.copy()[:i_max], window_length=w
            )

        # interpolation functions kwagrs
        # kwagrs_intrp = dict(bounds_error=False, fill_value=0)
        kwagrs_intp = dict(left=0, right=0)

        # step backwards from largest size bin
        for i in range(1, len(arr_temp) + 1):
            # get interpolation function of dN/dlogDp vs. Dp
            # interpolation must be done in every step because the
            # dN/dlogDp is being corrected in the loop

            # initialize signal to be removed
            R_mlt = 0

            # loop for desired number of multiple charges, starting from n=2
            for n in range(2, self.max_part_charges + 1):
                # multiple-charge size corresponding to i_th bin of Dp_vec
                Dp_mlt = self.d_inv_multipliers[f"n={n}"]["Dp_m_ext"][-i]

                if Dp_mlt > self.Dp_vec_ext[-1]:
                    continue
                else:
                    # get inversion multiplier at Dp_mlt size
                    m_inv = self.d_inv_multipliers[f"n={n}"]["mltp_ext"][-i]

                    # signal due to multiple charged particles to be removed from bin raw signal
                    y_intp = np.interp(Dp_mlt, self.Dp_vec_ext, arr_temp, **kwagrs_intp)
                    R_mlt_temp = y_intp / m_inv

                    if not np.isnan(R_mlt_temp):
                        # add contribution of current "n"
                        R_mlt += R_mlt_temp

            R_corr = max([0, R_to_invert_ext[-i] - R_mlt])
            arr_temp[-i] = R_corr * mtlp_ext[-i]

        # get copy of temporary array - this is the output result
        self.dN_dlogDp_arr = arr_temp[:i_max].copy()

    def _get_surface_and_volume(self):
        if np.all(self.dN_dlogDp_arr == 0):
            self.dS_dlogDp_arr = np.zeros_like(self.Dp_vec)
            self.dV_dlogDp_arr = np.zeros_like(self.Dp_vec)
            self.N_tot = 0
            self.S_tot = 0
            self.V_tot = 0
            self.R_tot = 0

        else:
            # get particle surface area and volume
            self.dS_dlogDp_arr = self.spider.get_particle_area(
                self.Dp_vec * 1e-3, self.dN_dlogDp_arr
            )
            self.dV_dlogDp_arr = self.spider.get_particle_volume(
                self.Dp_vec * 1e-3, self.dN_dlogDp_arr
            )

            # total particle number, surface, and volume concentration
            self.N_tot = np.nansum(self.dN_dlogDp_arr * self.dlogDp_const)
            self.S_tot = np.nansum(self.dS_dlogDp_arr * self.dlogDp_const)
            self.V_tot = np.nansum(self.dV_dlogDp_arr * self.dlogDp_const)
            self.R_tot = np.nansum(self.R_arr)

        # pack into dictionaries
        self.dC_dlogDp = dict(
            N=self.dN_dlogDp_arr,
            S=self.dS_dlogDp_arr,
            V=self.dV_dlogDp_arr,
            R=self.R_arr,
        )
        self.C_tot = dict(N=self.N_tot, S=self.S_tot, V=self.V_tot, R=self.R_tot)

    def _get_dg_sg(self):
        ### Geometric mean diameter (dg) & standard deviation (sg) ###

        if np.all(self.dN_dlogDp_arr == 0):
            self.dg_N, self.dg_S, self.dg_V, self.dg_R = [np.nan for _ in range(4)]
            self.sg_N, self.sg_S, self.sg_V, self.sg_R = [np.nan for _ in range(4)]

        else:
            # calculate GMD
            dN_arr = self.dN_dlogDp_arr * self.dlogDp_const
            temp_N_sum = np.ma.masked_invalid(dN_arr * np.log(self.Dp_vec)).sum()
            self.dg_N = np.exp(temp_N_sum / self.N_tot)

            dS_arr = self.dS_dlogDp_arr * self.dlogDp_const
            temp_S_sum = np.ma.masked_invalid(dS_arr * np.log(self.Dp_vec)).sum()
            self.dg_S = np.exp(temp_S_sum / self.S_tot)

            dV_arr = self.dV_dlogDp_arr * self.dlogDp_const
            temp_V_sum = np.ma.masked_invalid(dV_arr * np.log(self.Dp_vec)).sum()
            self.dg_V = np.exp(temp_V_sum / self.V_tot)

            temp_R_sum = np.ma.masked_invalid(self.R_arr * np.log(self.Dp_vec)).sum()
            self.dg_R = np.exp(temp_R_sum / self.R_tot)

            # calculate sg
            temp_N_calc = dN_arr * (np.ma.log(self.Dp_vec / self.dg_N)) ** 2
            temp_N_sum_2 = np.ma.masked_invalid(temp_N_calc).sum()
            self.sg_N = np.exp(np.sqrt(temp_N_sum_2 / self.N_tot))

            temp_S_calc = dS_arr * (np.ma.log(self.Dp_vec / self.dg_S)) ** 2
            temp_S_sum_2 = np.ma.masked_invalid(temp_S_calc).sum()
            self.sg_S = np.exp(np.sqrt(temp_S_sum_2 / self.S_tot))

            temp_V_calc = dV_arr * (np.ma.log(self.Dp_vec / self.dg_V)) ** 2
            temp_V_sum_2 = np.ma.masked_invalid(temp_V_calc).sum()
            self.sg_V = np.exp(np.sqrt(temp_V_sum_2 / self.V_tot))

            temp_R_calc = self.R_arr * (np.ma.log(self.Dp_vec / self.dg_R)) ** 2
            temp_R_sum_2 = np.ma.masked_invalid(temp_R_calc).sum()
            self.sg_R = np.exp(np.sqrt(temp_R_sum_2 / self.R_tot))

            # check where dg & sg statistics are non valid and replace with NaN values
            is_dg_non_valid = not (self.Dp_vec[0] < self.dg_N < self.Dp_vec[-1])
            is_sg_non_valid = (is_dg_non_valid) or (not (1 < self.sg_N < 5))

            if is_dg_non_valid:
                self.dg_N, self.dg_S, self.dg_V, self.dg_R = [np.nan for _ in range(4)]
            if is_sg_non_valid:
                self.sg_N, self.sg_S, self.sg_V, self.sg_R = [np.nan for _ in range(4)]

        # pack into dictionaries
        self.dg = dict(N=self.dg_N, S=self.dg_S, V=self.dg_V, R=self.dg_R)
        self.sg = dict(N=self.sg_N, S=self.sg_S, V=self.sg_V, R=self.sg_R)

    def invert(self):
        # get mean HV and ncc in scan
        self._get_mean_hv_ncc()

        # bin raw data in log-spaced bins according to input resolution
        # self._interp_raw_data()
        self._bin_raw_data()

        # get inversion Zp and Dp_m arrays
        self._get_Zp_and_Dp_m_arrays()

        #  get inversion multipliers
        self._get_inversion_multipliers()

        # invert data
        self._invert_raw_data()

        # get particle surface and volume concentration
        self._get_surface_and_volume()

        # get size distribution GMD & sg
        self._get_dg_sg()

        # print(self.dN_dlogDp_arr)

        return {
            "Dp": self.Dp_vec,
            "dC_dlogDp": self.dC_dlogDp,
            "C_tot": self.C_tot,
            "dg": self.dg,
            "sg": self.sg,
            "dlogDp": self.dlogDp_const,
            "is_up": self.data["is_up"],
            "is_neg_HV": self.data["is_neg_HV"],
            # "mlt_sngl_out": self.mlt_sngl_out,
        }

    @staticmethod
    def _get_output_Dp_arr(
        scan_settings: dict,
        inversion_settings: dict,
        cal_params: dict,
    ):
        """generate output Dp array from scan settings"""
        Dp_min, Dp_max = [], []

        # DMA object input
        P_min = inversion_settings["T_P_lims"]["Pmin"]
        P_max = inversion_settings["T_P_lims"]["Pmax"]
        T_max = inversion_settings["T_P_lims"]["Tmax"]
        gas = inversion_settings["gas"]
        dma_geom = inversion_settings["dma"]
        Qsh = scan_settings["Qsh"]
        Qa = scan_settings["Qa"]

        # scan voltage settings
        Vmin = scan_settings["Vmin"]
        Vmax = scan_settings["Vmax"]
        tau = scan_settings["tau"]
        f_Hz = scan_settings["f_Hz"]

        # DMA sizing calibration parameter
        f_cal = cal_params["f_cal"]

        # desired output resolution (will be limited to raw data max)
        channel_res = inversion_settings["channel_res"]

        # get range of Dp based on DMA and ambient conditions
        for p in [P_min, P_max]:
            dma = DMA(T_max, p, gas, dma_geom, Qsh, Qa)
            Dp_min.append(dma.V_to_Dp(Vmin, f_cal))
            Dp_max.append(dma.V_to_Dp(Vmax, f_cal))

        Dp_min = np.max(Dp_min).round(2)
        Dp_max = np.min(Dp_max).round(2)

        # generate output Dp array (geometric sequence)
        if "scan" in scan_settings["mode"]:
            # get scan raw bins number
            t_r = tau * np.log(Vmax / Vmin)
            n_raw = int(t_r * f_Hz)

            Dp_dec = np.log10(Dp_max / Dp_min)
            n_req = np.ceil(channel_res * Dp_dec).astype(int)

            n_out = min([n_raw, n_req])  # limit to n_raw

            # return output array
            return np.geomspace(Dp_min, Dp_max, n_out)

        else:  # stepping mode
            return np.geomspace(Dp_min, Dp_max, scan_settings["N_steps"])
