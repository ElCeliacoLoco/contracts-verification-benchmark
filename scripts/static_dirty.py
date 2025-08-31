import pandas as pd
import os
import json
import csv

# === CONFIGURAZIONE ===
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
cartella_sol = os.path.join(SCRIPT_DIR, "./versions")   # cartella con le versioni dei contratti
csv_imported = os.path.join(SCRIPT_DIR, "fixed_dataset.csv")    # CSV con version, property e ground truths
json_properties = os.path.join(SCRIPT_DIR, "skeleton.json") # JSON importato dal benchmark
csv_properties = os.path.join(SCRIPT_DIR, "properties.csv")  # CSV con proprietà e descrizioni (punto e virgola come separatore)
output_csv = os.path.join(SCRIPT_DIR, "dirty.csv")



def json_to_csv(json_file, csv_file): #skeleton.json to CSV per la lettura
    # Carica il JSON
    with open(json_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    # Prende solo le properties dal JSON
    properties = data.get("properties", {})

    # Scrive il CSV
    with open(csv_file, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter=";", quotechar='"', quoting=csv.QUOTE_MINIMAL)
        writer.writerow(["property", "property_description"])
        
        for key, description in properties.items():
            writer.writerow([key, description])

# === 1. Caricamento CSV ===
# Carica CSV

# Legge solo le prime 3 colonne
df_imported = pd.read_csv(csv_imported, usecols=[0, 1, 2], quotechar='"')  # 0-based index

df_imported = df_imported[["version", "property", "truth"]]

# genera il CSV da skeleton.json
json_to_csv(json_properties, csv_properties)

# ora leggi il CSV appena generato
df_properties = pd.read_csv(csv_properties, sep=';')  # semicolon-separated

# === 2. Merge property_description ===
df = df_imported.merge(df_properties, on="property", how="left")

# === 3. truth -> TRUE/FALSE (stringhe, non numeri) ===
df["ground_truth"] = df["truth"].map({0: "FALSE", 1: "TRUE"})

# === 4. Legge tutti i .sol e crea mappa {contract_id_senza_ext: codice} ===
solidity_map = {}
for filename in os.listdir(cartella_sol):
    if filename.endswith(".sol"):
        path = os.path.join(cartella_sol, filename)
        with open(path, "r", encoding="utf-8") as f:
            contract_id = os.path.splitext(filename)[0]  # es. Bank_v1
            solidity_map[contract_id] = f.read()

# === 5. Risoluzione dinamica del contract_id dalla version (v1, v2, ...):
def resolve_contract_id(version: str) -> str | None:
    # cerca chiavi che terminano con "_vX"
    needle = f"_{version}"
    candidates = [k for k in solidity_map.keys() if k.endswith(needle)]
    if len(candidates) == 1:
        return candidates[0]
    # fallback: se esiste "Bank_vX" (o altro prefisso noto) puoi personalizzare qui
    # return f"Bank_{version}" if f"Bank_{version}" in solidity_map else None
    return candidates[0] if candidates else None

df["contract_id"] = df["version"].apply(resolve_contract_id)
if df["contract_id"].isna().any():
    missing = df[df["contract_id"].isna()]["version"].unique().tolist()
    raise ValueError(f"Impossibile risolvere contract_id per le versioni: {missing}. "
                     f"Verifica i nomi file in {cartella_sol} (es. XXX_v1.sol).")

# === 6. Aggiorna il codice solidity ===
df["solidity_code"] = df["contract_id"].map(solidity_map)

# === 7. Prepara l'output finale ===
df_out = df[["contract_id", "property", "solidity_code", "property_description", "ground_truth"]] \
           .rename(columns={"property": "property_id"})

# === 8. Writer manuale per forzare virgolette su property_description (e su solidity_code) ===
def csv_field(value, always_quote=False):
    """Ritorna il campo formattato CSV con escape RFC4180.
    always_quote=True forza le virgolette anche se non strettamente necessarie.
    """
    if value is None:
        value = ""
    s = str(value)
    # Escape delle virgolette raddoppiandole
    s_escaped = s.replace('"', '""')
    # Deve essere quotato se contiene delimitatori o se è richiesto
    needs_quote = always_quote or any(c in s_escaped for c in [',', '"', '\n', '\r'])
    return f'"{s_escaped}"' if needs_quote else s_escaped



with open(output_csv, "w", encoding="utf-8", newline="") as f:
    # intestazione
    f.write("contract_id,property_id,solidity_code,property_description,ground_truth\n")
    # righe
    for _, row in df_out.iterrows():
        contract_id = csv_field(row["contract_id"], always_quote=False)
        property_id = csv_field(row["property_id"], always_quote=False)
        # Il codice Solidity è quasi sempre multilinea: quotiamolo sempre
        solidity_code = csv_field(row["solidity_code"], always_quote=True)
        # property_description: deve SEMPRE avere le virgolette
        prop_desc = csv_field(row["property_description"], always_quote=True)
        # ground_truth: senza virgolette (TRUE/FALSE)
        ground_truth = csv_field(row["ground_truth"], always_quote=False)

        line = ",".join([contract_id, property_id, solidity_code, prop_desc, ground_truth]) + "\n"
        f.write(line)

print(f"CSV generato in: {output_csv}")


