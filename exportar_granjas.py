"""Descarga de Brain todas las granjas con sus lotes, silos y programa.

Uso (desde la carpeta del proyecto, donde esta app.py):
    python exportar_granjas.py

Genera:
    granjas_completo.json  -> todo junto, una entrada por granja
    granjas.csv            -> resumen de una fila por granja (se abre con Excel)
    silos.csv, lotes.csv, programa.csv, piensos.csv -> detalle
"""

import csv
import json

import app

SEP = ";"  # Excel en espanol abre bien los CSV separados por punto y coma


def llamar(funcion, *args, **kwargs):
    """Llama a un helper de Brain y devuelve (resultado, error)."""
    try:
        return funcion(*args, **kwargs) or {}, ""
    except Exception as exc:
        return {}, str(exc)


def etapa_actual(rows):
    """ENGORDE: la etapa mas alta con Real > 0; si todas son 0, la etapa 1."""
    con_consumo = [r for r in rows if (r.get("Real") or 0) > 0]
    if con_consumo:
        return max(con_consumo, key=lambda r: int(r.get("Etapa") or 0))
    return min(rows, key=lambda r: int(r.get("Etapa") or 999)) if rows else None


def guardar_csv(nombre, filas):
    if not filas:
        return
    columnas = []
    for fila in filas:
        for clave in fila:
            if clave not in columnas:
                columnas.append(clave)
    with open(nombre, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columnas, delimiter=SEP)
        writer.writeheader()
        writer.writerows(filas)


def main():
    farms_resp, error = llamar(app.get_farms, vigente_only=False)
    if error:
        print(f"No se pudo conectar con Brain: {error}")
        return
    farms = farms_resp.get("farms") or []
    print(f"{len(farms)} granjas encontradas. Descargando detalle...")

    piensos = (llamar(app.get_piensos)[0]).get("piensos") or []

    completo, resumen, filas_silos, filas_lotes, filas_programa = [], [], [], [], []

    for i, farm in enumerate(farms, 1):
        codigo = str(farm.get("Granja"))
        print(f"  [{i}/{len(farms)}] {codigo} {farm.get('Nombre')}")

        lotes_resp, err_lotes = llamar(app.get_farm_lots, codigo)
        silos_resp, err_silos = llamar(app.get_farm_silos, codigo)
        prog_resp, err_prog = llamar(app.get_farm_program, codigo)

        lotes = lotes_resp.get("lots") or []
        silos = silos_resp.get("silos") or []
        programa = prog_resp.get("program") or {}
        rows = programa.get("rows") or []
        tipo = str(programa.get("program_type") or farm.get("TipoGranja") or "").upper()

        completo.append({
            "granja": farm,
            "lotes": lotes,
            "silos": silos,
            "programa": programa,
            "errores": {k: v for k, v in {
                "lotes": err_lotes, "silos": err_silos, "programa": err_prog,
            }.items() if v},
        })

        lotes_activos = [str(l.get("Lote")) for l in lotes if l.get("Estado") is True]
        fila = {
            "Granja": codigo,
            "Nombre": farm.get("Nombre"),
            "Tipo": tipo,
            "Localidad": farm.get("Localidad"),
            "Vigente": "Si" if farm.get("Vigente") else "No",
            "LotesActivos": ", ".join(lotes_activos) or "NINGUNO",
            "NumSilos": len(silos),
            "CapacidadTotal": sum(int(s.get("Capacidad") or 0) for s in silos),
            "EtapaActual": "",
            "PiensoActual": "",
            "PendienteEtapa": "",
            "Errores": "; ".join(e for e in (err_lotes, err_silos, err_prog) if e),
        }
        if tipo == "ENGORDE" and rows:
            actual = etapa_actual(rows)
            fila["EtapaActual"] = actual.get("Etapa")
            fila["PiensoActual"] = actual.get("Pienso")
            fila["PendienteEtapa"] = int(actual.get("Prevista") or 0) - int(actual.get("Real") or 0)
        resumen.append(fila)

        for s in silos:
            filas_silos.append({"Granja": codigo, "Silo": s.get("Silo"), "Capacidad": s.get("Capacidad")})
        for l in lotes:
            filas_lotes.append({
                "Granja": codigo, "Lote": l.get("Lote"),
                "Activo": "Si" if l.get("Estado") is True else "No",
                "FechaEntrada": l.get("FechaEntrada"), "Cantidad": l.get("Cantidad"),
            })
        for r in rows:
            fila_prog = {"Granja": codigo, "Tipo": tipo, **{k: v for k, v in r.items() if k != "Granja"}}
            if tipo == "ENGORDE":
                prevista = float(r.get("Prevista") or 0)
                fila_prog["Minimo"] = round(prevista * (1 - float(r.get("DesvioInf") or 0) / 100))
                fila_prog["Maximo"] = round(prevista * (1 + float(r.get("Desvio") or 0) / 100))
            filas_programa.append(fila_prog)

    with open("granjas_completo.json", "w", encoding="utf-8") as f:
        json.dump({"granjas": completo, "piensos": piensos}, f, indent=2, ensure_ascii=False)
    guardar_csv("granjas.csv", resumen)
    guardar_csv("silos.csv", filas_silos)
    guardar_csv("lotes.csv", filas_lotes)
    guardar_csv("programa.csv", filas_programa)
    guardar_csv("piensos.csv", piensos)

    print("\nListo. Ficheros: granjas_completo.json, granjas.csv, silos.csv, "
          "lotes.csv, programa.csv, piensos.csv")


if __name__ == "__main__":
    main()
