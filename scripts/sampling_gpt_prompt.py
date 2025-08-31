import pandas as pd
import csv
import json
import re
import time
import random
from openai import OpenAI
import os

# ----------------------------
# CONFIGURATION
# ----------------------------

MODEL_NAME = "gpt-4o"  # o "gpt-4o-mini" per risparmiare crediti
TEMPERATURE = 0
MAX_TOKENS = 300

# Modifica se usi un input file diverso
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_FILE = os.path.join(SCRIPT_DIR, "dirty.csv")
OUTPUT_FILE = os.path.join(SCRIPT_DIR, "llm_property_check_results.csv")
KEY_FILE = os.path.join(SCRIPT_DIR, "openai_api_key.txt")
with open(KEY_FILE, "r", encoding="utf-8") as f:
    API_KEY = f.read().strip()

USE_API = True  # False = simulazione senza chiamate API

client = OpenAI(api_key=API_KEY)

import re

# Generatore nome di fixed file
FIXED_FILE = INPUT_FILE + ".fixed.csv"

# Leggi tutto il testo
with open(INPUT_FILE, "r", encoding="utf-8") as f:
    raw_text = f.read()

lines = raw_text.splitlines()
header = lines[0]
body_text = "\n".join(lines[1:])  # tutto tranne header


pattern = re.compile(
    r'^([A-Za-z0-9][A-Za-z0-9_\-]*_v[0-9]+),([^,]*),"((?:[^"]|"")*)","((?:[^"]|"")*)",(TRUE|FALSE)\s*$',
    re.MULTILINE
)




fixed_lines = [header]

for match in pattern.finditer(body_text):
    contract_id, property_id, code, prop_desc, ground_truth = match.groups()
    
    # Fissa newline interni
    code_fixed = code.replace("\r\n", "\n").replace("\n", r"\n")
    
    # Raddoppia le virgolette interne
    code_fixed = code_fixed.replace('"', '""')
    
    fixed_line = f'{contract_id},{property_id},"{code_fixed}",{prop_desc},{ground_truth}'
    fixed_lines.append(fixed_line)

# Salva file sistemato

with open(FIXED_FILE, "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f, quoting=csv.QUOTE_ALL)
    writer.writerow(["contract_id","property_id","solidity_code","property_description","ground_truth"])
    for match in pattern.finditer(body_text):
        contract_id, property_id, code, prop_desc, ground_truth = match.groups()
        code_fixed = code.replace("\r\n", "\n").replace("\n", r"\n").replace('"','""')
        prop_desc_fixed = prop_desc.replace('\r\n','\n').replace('\n', r'\n').replace('"','""')
        writer.writerow([contract_id, property_id, code_fixed, prop_desc_fixed, ground_truth])

print(f"File sistemato salvato come: {FIXED_FILE}")


# Ora Pandas dovrebbe leggerlo senza errori

df = pd.read_csv(
    FIXED_FILE,
    sep=",",
    quotechar='"',
    engine="python",
    index_col=False
)

#print(df.columns)  # per verificare i nomi delle colonne
#print(df.head())


# ----------------------------
# 1. LOAD DATASET
# ----------------------------



required_cols = {"contract_id", "property_id", "solidity_code", "property_description", "ground_truth"}
if not required_cols.issubset(df.columns):
    raise ValueError(f"Input CSV must have columns: {required_cols}")




# ----------------------------
# 2. SAMPLING LOGIC
# ----------------------------

selected_rows = []

for prop_id, group in df.groupby("property_id"):
    true_rows = group[group["ground_truth"] == True]
    false_rows = group[group["ground_truth"] == False]

    P = len(true_rows)
    N = len(false_rows)
    k = min(P, N)

    if k == 0:
        chosen = group.sample(n=min(3, len(group)), random_state=42)
    else:
        if P < N:
            minority = true_rows
            majority = false_rows
        else:
            minority = false_rows
            majority = true_rows

        chosen = pd.concat([
            minority,
            majority.sample(n=k, random_state=42)
        ])

    selected_rows.append(chosen)

df_sampled = pd.concat(selected_rows).reset_index(drop=True)

#df_sampled = df # Usa tutto il dataset - commenta se si vuole riattivare il sampling

# ----------------------------
# 3. PROMPT TEMPLATE
# ----------------------------

PROMPT_TEMPLATE = """You are an expert in Solidity smart contracts and formal verification. 

You will be given: 
1. A Solidity smart contract. 
2. A property to verify on the contract, expressed in natural language. 

Your task: 
- Analyze the contract carefully.
- Determine whether the contract ALWAYS satisfies the given property.
- If the property is FALSE, you MUST provide a concrete counterexample, for instance showing a state and/or a sequence of transactions that violate the property.
- If you are NOT SURE, respond "UNKNOWN".

Think step by step internally about whether the property holds, but DO NOT include your reasoning in the output.

Always respond ONLY in the following format:
ANSWER: [TRUE | FALSE | UNKNOWN]
EXPLANATION: <brief explanation citing relevant lines or functions>
COUNTEREXAMPLE: <if ANSWER=FALSE, provide one; otherwise write "N/A">
---
Smart Contract:
{code}
Property:
{property_desc}"""

#def clean_solidity_code(code: str) -> str:
#    """Rimuove la riga con /// @custom:version"""
#    return "\n".join(
#        line for line in code.splitlines() if "/// @custom:version" not in line
#    )

def build_prompt(code, property_desc):
    code_cleaned = clean_solidity_code(code)
    return PROMPT_TEMPLATE.format(code=code_cleaned, property_desc=property_desc)

# ----------------------------
# 4. LLM QUERY FUNCTION
# ----------------------------



def clean_solidity_code(code: str) -> str:
    # Ripristina newline veri e rimuove la riga con /// @custom:version
    code_with_newlines = code.replace("\\n", "\n")
    return "\n".join(
        line for line in code_with_newlines.splitlines()
        if "/// @custom:version" not in line
    )


def query_gpt(prompt):
    if USE_API:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS
        )
        return response.choices[0].message.content.strip()
    else:
        return "ANSWER: UNKNOWN\nEXPLANATION: (simulation mode)"
    

    

# ----------------------------
# 5. PARSE LLM OUTPUT
# ----------------------------

def parse_response(text):
    match = re.search(
        r"ANSWER:\s*(.*?)\s*EXPLANATION:\s*(.*?)\s*COUNTEREXAMPLE:\s*(.*)",
        text,
        re.DOTALL | re.IGNORECASE
    )
    if match:
        answer = match.group(1).strip().upper()
        explanation = match.group(2).strip()
        counterexample = match.group(3).strip()
    else:
        answer, explanation, counterexample = "PARSE_ERROR", text.strip(), "N/A"
    return answer, explanation, counterexample


# ----------------------------
# Funzione di sanitizzazione per il CSV
# ----------------------------

def sanitize_for_csv(text):
    """Raddoppia le virgolette e sostituisce newline reali con \n."""
    if not isinstance(text, str):
        return text
    text = text.replace('"', '""')
    text = re.sub(r"\r?\n", r"\\n", text)
    return text


# ----------------------------
# 6. PROCESS DATASET
# ----------------------------

results = []
for idx, row in df_sampled.iterrows():
    prompt = build_prompt(str(row["solidity_code"]), row["property_description"])
    print(prompt) # per verificare il prompt
    response_text = query_gpt(prompt)
    time.sleep(0.2)

    answer, explanation, counterexample = parse_response(response_text)

    results.append({
        "contract_id": row["contract_id"],
        "property_id": row["property_id"],
        "ground_truth": row["ground_truth"],
        "llm_answer": answer,
        "llm_explanation": explanation,
        "llm_counterexample": counterexample,
        "raw_output": response_text
    })


results_df = pd.DataFrame(results)

# Applica sanitizzazione sulle colonne di testo potenzialmente problematiche
results_df["llm_explanation"] = results_df["llm_explanation"].apply(sanitize_for_csv)
results_df["llm_counterexample"] = results_df["llm_counterexample"].apply(sanitize_for_csv)
results_df["raw_output"] = results_df["raw_output"].apply(sanitize_for_csv)




results_df.to_csv(OUTPUT_FILE, index=False, quoting=csv.QUOTE_ALL)

print(f"Results saved to {OUTPUT_FILE}")
