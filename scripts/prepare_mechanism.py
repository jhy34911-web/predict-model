#!/usr/bin/env python3
"""Verify or explicitly regenerate the pinned JetSurF YAML without executing CTI.

The upstream CTI is Python syntax. It is inspected as an AST with a deliberately
small literal-only grammar; it is never imported, eval'd, exec'd or passed to
cti2yaml. This retains the 2018 NASA refits absent from the older CHEMKIN thermo.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "data/mechanisms"
COMMIT = "202dd972cf83583570a1090864e3fa3c8ddb5be5"
HASHES = {
    "README.upstream.md": "c720cd1ee8bccb2613e9d95cc91596ca251cc726161ca97967a17dc1b0cd41f2",
    "Trandat.txt": "97ef81c2011efabfe7f83a8f32cd0c3cc20aa0ea476588bdcc33016dbdc12fea",
    "Thermdat.txt": "d82af906dca690df033e6a3cf925dc249ccd584a99c74868b79499a9a838d66b",
    "UPSTREAM_LICENSE.txt": "9eb6f69d48a1dd764e8a33f14a584f460d3cec653477c136a95dd6df9c249211",
    "Mech_JetSurF2.0.txt": "5dbb5e87bd7baa68fd0b8aa332868012c4ff91cd4f03cde6bdcde1873480ae66",
    "JetSurf2.cti": "1ff92ad3986ab63d5fece145ae3865450e02c2aceccda68bfc4ceaa350a4c57c",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_sources() -> None:
    for name, expected in HASHES.items():
        path = DIRECTORY / "source" / name
        if sha256(path) != expected:
            raise ValueError(f"Pinned upstream artifact changed: {name}")


def call(node: ast.AST, expected: str) -> ast.Call:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != expected:
        raise ValueError(f"Expected literal {expected}(...) syntax")
    if any(k.arg is None for k in node.keywords):
        raise ValueError("Expanded keyword arguments are not admitted")
    return node


def literal(node: ast.AST):
    return ast.literal_eval(node)


def kwargs(node: ast.Call, allowed: set[str]) -> dict:
    keys = {k.arg for k in node.keywords}
    if not keys <= allowed or len(keys) != len(node.keywords):
        raise ValueError(f"Unrecognized or repeated source field: {keys - allowed}")
    return {k.arg: k.value for k in node.keywords}


def composition(value: str) -> dict:
    return {name: float(amount) for name, amount in (part.rsplit(":", 1) for part in value.split())}


def rate(values) -> dict:
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError("Arrhenius source must contain A, b, Ea")
    return dict(zip(["A", "b", "Ea"], values))


def translate() -> dict:
    check_sources()
    source = (DIRECTORY / "source/JetSurf2.cti").read_text()
    tree = ast.parse(source)
    species, reactions = [], []
    phase = None
    unit_count = 0
    for statement in tree.body:
        if not isinstance(statement, ast.Expr):
            raise ValueError("Executable statement rejected in legacy CTI")
        node = statement.value
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            continue
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            raise ValueError("Nonliteral legacy source expression rejected")
        name = node.func.id
        if name == "units":
            unit_count += 1
            fields = kwargs(node, {"length", "time", "quantity", "act_energy"})
            units = {k: literal(v) for k, v in fields.items()}
            if units != {"length": "cm", "time": "s", "quantity": "mol", "act_energy": "cal/mol"}:
                raise ValueError("Unexpected source unit system")
        elif name == "ideal_gas":
            if phase is not None:
                raise ValueError("Multiple phases not admitted")
            fields = kwargs(node, {"name", "elements", "species", "reactions", "transport", "initial_state"})
            initial = call(fields["initial_state"], "state")
            initial_fields = kwargs(initial, {"temperature", "pressure"})
            pressure = initial_fields["pressure"]
            if not isinstance(pressure, ast.Name) or pressure.id != "OneAtm":
                raise ValueError("Unexpected initial pressure expression")
            if literal(fields["reactions"]) != "all" or literal(fields["transport"]) != "Mix":
                raise ValueError("Unexpected source phase declaration")
            phase = {"name": literal(fields["name"]), "thermo": "ideal-gas",
                     "elements": literal(fields["elements"]).split(),
                     "species": literal(fields["species"]).split(), "kinetics": "gas",
                     "reactions": "all", "transport": "mixture-averaged",
                     "state": {"T": literal(initial_fields["temperature"]), "P": "1 atm"}}
        elif name == "species":
            fields = kwargs(node, {"name", "atoms", "note", "thermo", "transport"})
            thermo = fields["thermo"]
            if not isinstance(thermo, (ast.Tuple, ast.List)) or len(thermo.elts) != 2:
                raise ValueError("Expected two NASA7 ranges")
            parts = []
            for item in thermo.elts:
                item = call(item, "NASA")
                if len(item.args) != 2 or item.keywords:
                    raise ValueError("Unexpected NASA syntax")
                limits, coefficients = map(literal, item.args)
                if len(limits) != 2 or len(coefficients) != 7:
                    raise ValueError("Unexpected NASA7 data length")
                parts.append((limits, coefficients))
            if parts[0][0][1] != parts[1][0][0]:
                raise ValueError("NASA7 intervals do not meet")
            transport = call(fields["transport"], "gas_transport")
            transport_fields = kwargs(transport, {"geom", "diam", "well_depth", "dipole", "polar", "rot_relax"})
            translation = {"geom": "geometry", "diam": "diameter", "well_depth": "well-depth",
                           "dipole": "dipole", "polar": "polarizability", "rot_relax": "rotational-relaxation"}
            transport_data = {"model": "gas", **{translation[k]: literal(v) for k, v in transport_fields.items()}}
            species.append({"name": literal(fields["name"]), "composition": composition(literal(fields["atoms"])),
                            "thermo": {"model": "NASA7", "temperature-ranges": [parts[0][0][0], parts[0][0][1], parts[1][0][1]],
                                       "data": [parts[0][1], parts[1][1]], "note": literal(fields["note"])},
                            "transport": transport_data})
        elif name in {"reaction", "three_body_reaction", "falloff_reaction"}:
            fields = kwargs(node, {"options", "efficiencies", "falloff", "kf", "kf0"})
            if not node.args:
                raise ValueError("Missing reaction equation")
            row = {"equation": literal(node.args[0])}
            if name == "falloff_reaction":
                if len(node.args) != 1:
                    raise ValueError("Unexpected falloff positional fields")
                row.update({"type": "falloff", "high-P-rate-constant": rate(literal(fields["kf"])),
                            "low-P-rate-constant": rate(literal(fields["kf0"]))})
                if "falloff" in fields:
                    troe = call(fields["falloff"], "Troe")
                    row["Troe"] = {k: literal(v) for k, v in kwargs(troe, {"A", "T3", "T1", "T2"}).items()}
            else:
                if len(node.args) != 2:
                    raise ValueError("Unexpected elementary positional fields")
                row["rate-constant"] = rate(literal(node.args[1]))
                if name == "three_body_reaction":
                    row["type"] = "three-body"
            if "efficiencies" in fields:
                row["efficiencies"] = composition(literal(fields["efficiencies"]))
            if "options" in fields:
                if literal(fields["options"]) != "duplicate":
                    raise ValueError("Unexpected reaction option")
                row["duplicate"] = True
            reactions.append(row)
        else:
            raise ValueError(f"Unrecognized executable source call: {name}")
    if unit_count != 1 or phase is None or len(species) != 348 or len(reactions) != 2163:
        raise ValueError("Pinned mechanism dimensions differ from reviewed source")
    if phase["species"] != [item["name"] for item in species]:
        raise ValueError("Species definition ordering differs from phase ordering")
    return {"description": "JetSurF 2.0; Caltech/JES July 1 2018 NASA thermodynamic refits. "
            "Static literal-only conversion of pinned upstream CTI; source never executed. "
            "Reference pressure around 1 atm. Not validated for industrial naphtha steam cracking.",
            "units": {"length": "cm", "time": "s", "quantity": "mol", "activation-energy": "cal/mol"},
            "phases": [phase], "species": species, "reactions": reactions}


def yaml_bytes() -> bytes:
    from ruamel.yaml import YAML
    serializer = YAML()
    serializer.width = 120
    stream = io.StringIO()
    serializer.dump(translate(), stream)
    return stream.getvalue().encode()


def reactant_order(equation: str) -> float:
    """Independently read CHEMKIN/CTI reactant order, excluding generic M."""
    left = re.split(r"<=>|=>|=", equation)[0]
    left = re.sub(r"\(\+\s*M\)", "", left)
    order = 0.0
    for term in left.split("+"):
        term = term.strip()
        if term == "M":
            continue
        parsed = re.fullmatch(r"(?:(\d+(?:\.\d+)?)\s*)?([^\s]+)", term)
        if not parsed:
            raise ValueError(f"Cannot independently parse source reactants: {equation}")
        order += float(parsed.group(1) or 1)
    return order


def audit_loaded_literals(gas, source: dict) -> int:
    """Check all loaded rate conversions and NASA7 coefficients against CTI literals.

    cm^3/mol = 1e-3 m^3/kmol, so A_SI=A_source*1000**(1-order).
    cal/mol = 4184 J/kmol. High and low pressure limits have different orders.
    These checks inspect actual Cantera rate objects, independently of YAML units.
    """
    def close(actual, expected, context):
        if not math.isclose(float(actual), float(expected), rel_tol=3e-14, abs_tol=1e-30):
            raise ValueError(f"Source literal conversion differs: {context}: {actual} vs {expected}")

    for item, row in zip(gas.species(), source["species"], strict=True):
        if item.name != row["name"]:
            raise ValueError("Loaded species order differs from source")
        thermo = row["thermo"]
        expected = [thermo["temperature-ranges"][1], *thermo["data"][1], *thermo["data"][0]]
        for actual, reference in zip(item.thermo.coeffs, expected, strict=True):
            close(actual, reference, item.name + " NASA7")
        if item.composition != row["composition"]:
            raise ValueError("Loaded species atom composition differs from source")
    checked = 0
    for index, (reaction, row) in enumerate(zip(gas.reactions(), source["reactions"], strict=True)):
        order = reactant_order(row["equation"])
        if row.get("type") == "falloff":
            limits = [(reaction.rate.high_rate, row["high-P-rate-constant"], order),
                      (reaction.rate.low_rate, row["low-P-rate-constant"], order + 1)]
        else:
            if row.get("type") == "three-body":
                order += 1
            limits = [(reaction.rate, row["rate-constant"], order)]
        for loaded, original, reaction_order in limits:
            close(loaded.pre_exponential_factor, original["A"] * 1000 ** (1 - reaction_order), f"reaction {index} A")
            close(loaded.temperature_exponent, original["b"], f"reaction {index} b")
            close(loaded.activation_energy, original["Ea"] * 4184, f"reaction {index} Ea")
            checked += 1
        if reaction.duplicate != row.get("duplicate", False):
            raise ValueError(f"Duplicate flag differs at reaction {index}")
    return checked


def build() -> None:
    payload = yaml_bytes()
    output = DIRECTORY / "jetsurf2.yaml"
    output.write_bytes(payload)
    metadata = {"name": "JetSurF 2.0 · Caltech NASA refit 2018", "upstream_repository": "https://github.com/jiweiqi/CollectionOfMechanisms",
                "upstream_commit": COMMIT, "upstream_path": "JetSurf/2.0/JetSurf2.cti",
                "source_reference": "Wang et al., JetSurF version 2.0, September 19, 2010; JES thermodynamic refits July 1, 2018",
                "source_pressure_reference_atm": 1.0, "species": 348, "reactions": 2163,
                "source_temperature_range_k": [300, 2000], "conversion": "static_whitelisted_ast_literals_no_cti_execution",
                "yaml_sha256": hashlib.sha256(payload).hexdigest(),
                "source_files": [{"path": f"source/{name}", "sha256": value} for name, value in HASHES.items()],
                "kinetic_parameters_fitted": False, "plant_validated": False,
                "limitations": ["Original source is intended around 1 atm; pressure-dependent alternatives are comments, not active PLOG reactions.",
                                "Combustion surrogate mechanism used for research pyrolysis calculations; no matched naphtha plant yield validation.",
                                "Unsupported C5+ isoparaffins prevent a complete PIONA mapping."]}
    (DIRECTORY / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    verify()


def verify() -> None:
    import cantera as ct
    check_sources()
    metadata = json.loads((DIRECTORY / "metadata.json").read_text())
    output = DIRECTORY / "jetsurf2.yaml"
    if sha256(output) != metadata["yaml_sha256"]:
        raise ValueError("Converted YAML checksum differs from metadata")
    if output.read_bytes() != yaml_bytes():
        raise ValueError("Converted YAML differs from literal-only reconstruction")
    gas = ct.Solution(str(output))
    if (gas.n_species, gas.n_reactions) != (348, 2163):
        raise ValueError("Cantera mechanism dimensions differ")
    if metadata.get("upstream_commit") != COMMIT:
        raise ValueError("Mechanism source commit differs")
    rates = audit_loaded_literals(gas, translate())
    print(f"JetSurF source verification passed: 6 upstream hashes, deterministic AST/YAML, {gas.n_species} species, {gas.n_reactions} reactions; {rates} Arrhenius limits and all NASA7 coefficients independently checked.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Explicitly regenerate YAML and metadata from hash-pinned literals")
    parser.add_argument("--verify", action="store_true", help="Verify only (default)")
    args = parser.parse_args()
    build() if args.build else verify()
