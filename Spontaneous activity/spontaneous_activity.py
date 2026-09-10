import pandas as pd
from scipy.signal import find_peaks
from scipy.ndimage import gaussian_filter1d
import numpy as np
import plotly.express as px
import plotly.offline as po
from pathlib import Path
from configuration.config import CONFIG
import yaml
import os


def set_index(df: pd.DataFrame):
    matches = ["Time [s]", "", "time [s]", "Time", "time", "Time (s)", "Time (s) ", " Time (s)",
               "time (s)", "Time(s)", "time(s)", "T", "t", "tijd", "Tijd", "tijd (s)", "Tijd (s)",
               "tijd(s)", "Tijd(s)", "TIME", "TIJD", "tempo", "Tempo", "tempo (s)", "Tempo (s)",
               "tíma", "tíma (s)", "Tíma (s)", "Tíma"]
    if any(match in df.columns for match in matches):
        colnames = df.columns.tolist()
        match = ''.join(list(set(colnames) & set(matches)))
        tijd = [col for col in df.columns if match in col]
        df.set_index(tijd, inplace=True)
        df.dropna(inplace=True)
        return df.copy()
    else:
        return df.copy()


def calculate_noise_level(values: pd.Series):
    med = np.median(values)
    mad = np.median(np.abs(values - med))

    noise = mad / 1.4826
    noise = np.nan_to_num(noise, nan=0.0)

    return max(noise, 1e-12)


def calculate_baseline(values: pd.Series):
    minimum = values.min()
    maximum = values.max()
    span = maximum - minimum
    cutoff = minimum + span * CONFIG["constants"]["cut_off_percentage"]
    mask = (values >= minimum) & (values < cutoff)
    baseline = np.median(values[mask])
    return baseline


def smooth_column(column, window_length):

    return pd.Series(
        gaussian_filter1d(
            column.values,
            sigma=CONFIG["constants"]["smoothing_constant"],
        ),
        index=column.index
    )


def detect_local_max_idx(
        smoothed_trace: pd.Series,
        raw_trace: pd.Series,
        baseline: float
):

    signal = smoothed_trace.values - baseline

    # estimate noise from the lower part of the trace
    baseline_values = signal[
        signal < np.percentile(signal, 30)
    ]

    noise_level = calculate_noise_level(
        pd.Series(baseline_values)
    )

    prominence_threshold = max(
        CONFIG["constants"]["peak_threshold"],
        noise_level * 3
    )

    peaks, props = find_peaks(
        signal,
        prominence=prominence_threshold,
        distance=CONFIG["constants"].get(
            "minimum_peak_distance",
            5
        )
    )

    refined_peaks = []

    for peak in peaks:

        start = max(0, peak - 3)
        end = min(len(raw_trace), peak + 4)

        local_max = np.argmax(
            raw_trace.values[start:end]
        )

        refined_peaks.append(
            start + local_max
        )

    return refined_peaks

def extract_peak_values(column, max_idx, baseline):
    if len(max_idx) == 0:
        return 0, 0, 0, np.nan, np.nan
    peak_values = column.values[max_idx]
    max_value = np.max(peak_values) - baseline
    first_local_max_value = peak_values[0] - baseline
    max_time = column.index[np.argmax(column.values)] - CONFIG["constants"]["osc_start_time"]
    first_peak_series = column.where(column == first_local_max_value)
    first_peak_time = first_peak_series.idxmax() - CONFIG["constants"]["osc_start_time"]
    return np.mean(peak_values), max_value, first_local_max_value, max_time, first_peak_time


def calculate_auc(column, baseline):
    column=column.copy() - baseline
    column[column < 0] = 0
    return np.trapezoid(y=column)


def quantify(data: pd.DataFrame, df: pd.DataFrame, filename):
    oscillations = df.loc[CONFIG["constants"]["osc_start_time"]:CONFIG["constants"]["osc_end_time"], :]
    results = pd.DataFrame(index=["Basal", "Oscillations","Avg_amplitude", "Max_amplitude", "First_amplitude",
                                  "Osc_cells", "AUC", "t_MAX", "t_FIRST", "STD oscillations", "Genotype", "ID"],
                           columns=oscillations.columns, dtype=np.float64)

    #plot before smoothing
    po.plot(px.line(oscillations))
    smoothed_df = pd.DataFrame(columns=oscillations.columns, index=oscillations.index)

    for column_name, column in oscillations.items():
        basal = calculate_baseline(oscillations[column_name])
        results.loc["Basal", column_name] = basal
        smoothed_df[column_name] = smooth_column(column, CONFIG["constants"]["smoothing_constant"])
        max_idx = detect_local_max_idx(smoothed_df[column_name], oscillations[column_name], basal)
        avg_peak, max_peak, first_peak, t_max, t_first = extract_peak_values(oscillations[column_name], max_idx, basal)
        auc = calculate_auc(oscillations[column_name], basal)
        if oscillations[column_name].std() < CONFIG["constants"]["stdev_non-oscillating"]:
            results.loc["Oscillations", column_name] = 0
            results.loc["Osc_cells", column_name] = 0.0
            results.loc["STD oscillations", column_name] = oscillations[column_name].std()
        else:
            results.loc["Osc_cells", column_name] = 1.0
            results.loc["Oscillations", column_name] = len(max_idx)
            results.loc["STD oscillations", column_name] = oscillations[column_name].std()
        results.loc[["Avg_amplitude", "Max_amplitude", "First_amplitude", "t_MAX", "t_FIRST"], column_name] = avg_peak,\
                                                                                                              max_peak, \
                                                                                                              first_peak,\
                                                                                                              t_max, \
                                                                                                              t_first
        results.loc["AUC", column_name] = auc
        results.loc["Genotype", column_name] = CONFIG["Genotype"]
        if CONFIG["filename"] is None:
            results.loc["ID", column_name] = CONFIG["ID"] + filename.split("C=2")[1].split("_individual")[0]
        else:
            results.loc["ID", column_name] = CONFIG["ID"]

    #plot after smoothing
    po.plot(px.line(smoothed_df))

    results.loc["Osc_cells"] = results.loc["Osc_cells"].sum() / len(results.loc["Osc_cells"])
    return results



def main():
    path_data = CONFIG["paths"]["data"]
    path_osc = CONFIG["paths"]["results"]

    if CONFIG["filename"] is None:
        file_list = [filename for filename in os.listdir(path_data)
                     if filename[-5:] == ".xlsx" and os.path.isfile(path_data / filename)]
        for filename in file_list:
            df = pd.read_excel(path_data / filename, sheet_name=CONFIG["sheetname"], na_filter=True, engine='openpyxl')
            df.dropna(inplace=True)
            data = set_index(df)
            dataframe = data.copy()
            result = quantify(dataframe, df, filename)
            save_name = filename[:-5] + "_" + "_quantified.csv"
            save_name_yaml = filename[:-5] + "_" + "_parameters.yml"
            result.to_csv(path_osc / save_name, sep=";", decimal=".")
            with open(path_osc / save_name_yaml,
                      'w') as file:  # with zorgt er voor dat file.close niet meer nodig is na with block
                yaml.dump(CONFIG["constants"], file, sort_keys=False)
    else:
        df = pd.read_excel(path_data / CONFIG["filename"], sheet_name=CONFIG["sheetname"], na_filter=True,
                           engine='openpyxl')
        df.dropna(inplace=True)
        data = set_index(df)
        dataframe = data.copy()
        result = quantify(dataframe, df, CONFIG["filename"])
        save_name = CONFIG["filename"][:-5] + "_" + "_quantified.csv"
        save_name_yaml = CONFIG["filename"][:-5] + "_" + "_parameters.yml"
        result.to_csv(path_osc / save_name, sep=",", decimal=".")
        with open(path_osc / save_name_yaml,
                  'w') as file:  # with zorgt er voor dat file.close niet meer nodig is na with block
            yaml.dump(CONFIG["constants"], file, sort_keys=False)


if __name__ == '__main__':
    main()