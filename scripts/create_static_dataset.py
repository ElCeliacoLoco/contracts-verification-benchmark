import pandas as pd
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
input_file = os.path.join(SCRIPT_DIR, "llm_property_check_results.csv")
output_file = os.path.join(SCRIPT_DIR, "fixed_dataset.csv")

def transform_csv(input_file, output_file):
    # Legge solo le prime tre colonne del CSV di input
    df = pd.read_csv(input_file, usecols=[0, 1, 2])

    # Pulizia: rimuove spazi e converte in stringa maiuscola
    df['ground_truth'] = df['ground_truth'].astype(str).str.strip().str.upper()

    # Crea nuovo DataFrame con le trasformazioni richieste
    df_new = pd.DataFrame({
        "property": df["property_id"],
        "version": df["contract_id"].str.extract(r"(v\d+)")[0],
        "truth": df["ground_truth"].map({"TRUE": 1, "FALSE": 0})
    })

    # Salva il risultato
    df_new.to_csv(output_file, index=False)
    print(f"File trasformato salvato come {output_file}")

if __name__ == "__main__":
    transform_csv(input_file, output_file)
