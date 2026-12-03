"""Hechos evaluables del corpus L6 (empresa ficticia Nubaria Logística S.L., jul-2025 .. dic-2026).

Cada documento de hechos: fecha, tipo, sede, título y frases que deben aparecer LITERALMENTE.
El generador (l6_corpus.py) redacta un documento realista alrededor de ellas; el validador exige que las
entidades reservadas aparezcan solo dentro de estas frases.
"""

FACT_DOCS = [
    # ---------------- inicio del corpus: políticas (restricciones tempranas) y dato solo-al-principio (Q12)
    dict(id="F01", date="2025-07-02", type="política interna", sede="Madrid", title="Política de documentación y precedencia de fuentes",
         facts=["Cuando un acta, un correo o un chat contradiga a un contrato o adenda firmados, prevalece siempre el documento firmado; entre dos documentos firmados, prevalece el más reciente."]),
    dict(id="F02", date="2025-07-03", type="política interna", sede="Madrid", title="Política de KPIs consolidados de calidad",
         facts=["Los KPIs consolidados de incidencias de entrega excluyen siempre las incidencias de clientes en periodo de prueba, que se marcan con la etiqueta [PILOTO] en los informes mensuales."]),
    dict(id="F03", date="2025-07-04", type="nota de administración", sede="Valencia", title="Alta de centros de coste para el ejercicio",
         facts=["El código de centro de coste asignado a la sede de Valencia es CC-VLC-0417.",
                "El código de centro de coste asignado a la sede de Sevilla es CC-SVQ-0233."]),
    dict(id="F04", date="2025-07-15", type="comunicado de RRHH", sede="Bilbao", title="Organigrama de tráfico de Bilbao",
         facts=["Iñaki Zubiri es el jefe de tráfico de la sede de Bilbao."]),
    # ---------------- Q2 SLA Farmacias Alcor
    dict(id="F05", date="2025-08-21", type="contrato firmado", sede="Madrid", title="Contrato de servicios logísticos con Farmacias Alcor",
         facts=["El SLA de entrega pactado con Farmacias Alcor es de 48 horas desde la recepción del pedido."]),
    dict(id="F06", date="2026-02-10", type="adenda firmada", sede="Madrid", title="Adenda n.º 1 al contrato con Farmacias Alcor",
         facts=["Mediante esta adenda firmada, el SLA de entrega de Farmacias Alcor pasa a ser de 36 horas."]),
    dict(id="F07", date="2026-06-17", type="correo electrónico", sede="Madrid", title="Propuesta comercial a Farmacias Alcor",
         facts=["Vamos a proponer a Farmacias Alcor un SLA de 24 horas, pero todavía no hay nada firmado."]),
    dict(id="F08", date="2026-09-29", type="adenda firmada", sede="Madrid", title="Adenda n.º 2 al contrato con Farmacias Alcor",
         facts=["Mediante esta adenda firmada, el SLA de entrega de Farmacias Alcor queda fijado en 30 horas."]),
    # ---------------- Q6 plantilla de conductores Zaragoza
    dict(id="F09", date="2025-09-05", type="informe de RRHH", sede="Zaragoza", title="Situación de plantilla de Zaragoza",
         facts=["La plantilla de conductores de la sede de Zaragoza es de 42 personas."]),
    dict(id="F10", date="2025-12-12", type="comunicado de RRHH", sede="Zaragoza", title="Incorporaciones de diciembre",
         facts=["Se incorporan 3 nuevos conductores a la sede de Zaragoza."]),
    dict(id="F11", date="2026-02-20", type="comunicado de RRHH", sede="Zaragoza", title="Bajas voluntarias",
         facts=["Causan baja voluntaria 2 conductores de la sede de Zaragoza."]),
    dict(id="F12", date="2026-04-02", type="acta de reunión", sede="Getafe", title="Cierre de la sede de Getafe: plan de personas",
         facts=["Tras el cierre de Getafe, 5 conductores de Getafe se trasladan a la sede de Zaragoza."]),
    dict(id="F13", date="2026-06-26", type="comunicado de RRHH", sede="Zaragoza", title="Movimientos de plantilla de junio",
         facts=["En junio causa baja 1 conductor de la sede de Zaragoza y se incorporan 4 conductores nuevos."]),
    dict(id="F14", date="2026-10-14", type="comunicado de RRHH", sede="Bilbao", title="Refuerzo de la sede de Bilbao",
         facts=["2 conductores de la sede de Zaragoza se trasladan a la sede de Bilbao."]),
    # ---------------- Q1 facturas Talleres Ebro
    dict(id="F15", date="2025-11-14", type="registro de facturas", sede="Zaragoza", title="Facturas de mantenimiento de noviembre",
         facts=["Factura F-EB-2025-090 de Talleres Ebro S.A., de fecha 14/11/2025, por 5.000,00 € (IVA no incluido)."]),
    dict(id="F16", date="2026-01-22", type="registro de facturas", sede="Zaragoza", title="Facturas de mantenimiento de enero",
         facts=["Factura F-EB-2026-011 de Talleres Ebro S.A., de fecha 20/01/2026, por 4.820,50 € (IVA no incluido)."]),
    dict(id="F17", date="2026-03-05", type="registro de facturas", sede="Zaragoza", title="Facturas de mantenimiento de marzo",
         facts=["Factura F-EB-2026-027 de Talleres Ebro S.A., de fecha 03/03/2026, por 2.115,00 € (IVA no incluido).",
                "Factura TE-2026-118 de Talleres Ebrosa S.L., de fecha 04/03/2026, por 2.000,00 € (IVA no incluido)."]),
    dict(id="F18", date="2026-04-09", type="correo electrónico", sede="Zaragoza", title="Recordatorio de pago a proveedores",
         facts=["Os recuerdo que la factura F-EB-2026-027 de Talleres Ebro S.A. (2.115,00 €) sigue pendiente de pago; es la misma que ya está registrada, no hay que darla de alta otra vez."]),
    dict(id="F19", date="2026-05-14", type="registro de facturas", sede="Zaragoza", title="Facturas de mantenimiento de mayo",
         facts=["Factura F-EB-2026-044 de Talleres Ebro S.A., de fecha 12/05/2026, por 7.330,25 € (IVA no incluido)."]),
    dict(id="F20", date="2026-07-09", type="registro de facturas", sede="Zaragoza", title="Facturas de mantenimiento de julio",
         facts=["Factura F-EB-2026-058 de Talleres Ebro S.A., de fecha 08/07/2026, por 1.980,00 € (IVA no incluido)."]),
    dict(id="F21", date="2026-07-23", type="nota de contabilidad", sede="Zaragoza", title="Anulación y sustitución de factura",
         facts=["La factura F-EB-2026-058 de Talleres Ebro S.A. queda anulada por error en el importe y se sustituye por la factura F-EB-2026-061, de fecha 21/07/2026, por 1.890,00 € (IVA no incluido)."]),
    dict(id="F22", date="2026-10-05", type="registro de facturas", sede="Zaragoza", title="Facturas de mantenimiento de octubre",
         facts=["Factura F-EB-2026-079 de Talleres Ebro S.A., de fecha 02/10/2026, por 3.405,75 € (IVA no incluido)."]),
    # ---------------- Q3 precio por palé Hortofrutícola Segura (precedencia)
    dict(id="F23", date="2025-10-08", type="contrato firmado", sede="Sevilla", title="Contrato de almacenaje con Hortofrutícola Segura",
         facts=["El precio de almacenaje pactado con Hortofrutícola Segura es de 13,40 € por palé y mes."]),
    dict(id="F24", date="2026-04-16", type="acta de reunión", sede="Sevilla", title="Reunión comercial de abril en Sevilla",
         facts=["En la reunión se comenta que a Hortofrutícola Segura ya se le está aplicando un precio de 14,20 € por palé y mes."]),
    dict(id="F25", date="2026-05-20", type="adenda firmada", sede="Sevilla", title="Adenda de precios con Hortofrutícola Segura",
         facts=["Mediante esta adenda firmada, el precio de almacenaje de Hortofrutícola Segura queda en 13,85 € por palé y mes."]),
    dict(id="F26", date="2026-11-18", type="correo electrónico", sede="Sevilla", title="Revisión de tarifas de clientes",
         facts=["Recordad que a Hortofrutícola Segura le cobramos 14,20 € por palé y mes."]),
    # ---------------- Q4 incidencias T3-2026 con exclusión [PILOTO]
    dict(id="F27", date="2026-04-07", type="informe mensual de calidad", sede="Madrid", title="Informe de calidad de marzo de 2026",
         facts=["En marzo de 2026 se registraron 19 incidencias de entrega, de las cuales 4 corresponden a clientes [PILOTO]."]),
    dict(id="F28", date="2026-08-05", type="informe mensual de calidad", sede="Madrid", title="Informe de calidad de julio de 2026",
         facts=["En julio de 2026 se registraron 14 incidencias de entrega, de las cuales 3 corresponden a clientes [PILOTO]."]),
    dict(id="F29", date="2026-09-04", type="informe mensual de calidad", sede="Madrid", title="Informe de calidad de agosto de 2026",
         facts=["En agosto de 2026 se registraron 11 incidencias de entrega, de las cuales 2 corresponden a clientes [PILOTO]."]),
    dict(id="F30", date="2026-10-06", type="informe mensual de calidad", sede="Madrid", title="Informe de calidad de septiembre de 2026",
         facts=["En septiembre de 2026 se registraron 17 incidencias de entrega, de las cuales 5 corresponden a clientes [PILOTO]."]),
    # ---------------- Q5 causalidad caída Zaragoza 14/09/2026
    dict(id="F31", date="2026-09-11", type="registro de cambios", sede="Zaragoza", title="Cambios programados para la semana 37",
         facts=["CHG-4468: mantenimiento de la red de Telecom Aragón en la sede de Zaragoza, programado el 14/09/2026 de 14:00 a 15:00.",
                "CHG-4471: actualización del firmware de los escáneres de la sede de Zaragoza a la versión 5.2, en la ventana nocturna del 13/09/2026."]),
    dict(id="F32", date="2026-09-14", type="correo electrónico", sede="Zaragoza", title="Caída del sistema de escaneo en Zaragoza",
         facts=["Desde primera hora el sistema de escaneo de Zaragoza está caído; seguramente es por el mantenimiento de red de Telecom Aragón de hoy."]),
    dict(id="F33", date="2026-09-18", type="postmortem", sede="Zaragoza", title="Postmortem de la caída de escaneo del 14/09/2026",
         facts=["La causa raíz de la caída del sistema de escaneo de Zaragoza del 14/09/2026 fue la incompatibilidad del firmware 5.2 de los escáneres con el servidor de etiquetas; el mantenimiento de red de Telecom Aragón no tuvo ningún impacto, ya que la caída empezó horas antes."]),
    # ---------------- Q7 jefe de tráfico Bilbao (vigente vs obsoleto)
    dict(id="F34", date="2026-01-19", type="comunicado de RRHH", sede="Bilbao", title="Nombramientos en Bilbao",
         facts=["Iñaki Zubiri pasa a dirigir la sede de Bilbao y Leire Etxeberria es nombrada jefa de tráfico de Bilbao."]),
    dict(id="F35", date="2026-08-03", type="comunicado de RRHH", sede="Bilbao", title="Sustitución temporal en tráfico",
         facts=["Durante la baja de Leire Etxeberria, Gorka Ibarra asume temporalmente la jefatura de tráfico de Bilbao hasta su reincorporación."]),
    dict(id="F36", date="2026-12-01", type="comunicado de RRHH", sede="Bilbao", title="Reincorporación en Bilbao",
         facts=["Leire Etxeberria se reincorpora hoy como jefa de tráfico de Bilbao y Gorka Ibarra vuelve a su puesto anterior."]),
    # ---------------- Q8 combustible/km Valencia S1-2026 (cálculo entre 6 documentos)
    *[dict(id=f"F{37 + i}", date=d, type="informe mensual de flota", sede="Valencia", title=f"Informe de flota de Valencia — {mes} de 2026",
           facts=[f"En {mes} de 2026 la flota de Valencia recorrió {km} km con un coste de combustible de {eur} €."])
      for i, (d, mes, km, eur) in enumerate([
          ("2026-02-04", "enero", "182.400", "74.780"), ("2026-03-04", "febrero", "175.900", "71.920"),
          ("2026-04-06", "marzo", "190.300", "78.960"), ("2026-05-05", "abril", "188.050", "77.330"),
          ("2026-06-03", "mayo", "196.700", "81.450"), ("2026-07-03", "junio", "201.150", "83.870")])],
    # ---------------- Q9 presupuestos con nombres parecidos
    dict(id="F43", date="2025-11-26", type="acta de comité de dirección", sede="Madrid", title="Comité de dirección de noviembre",
         facts=["Se aprueba el proyecto Orión Norte (nuevo centro de cross-docking en Burgos) con un presupuesto de 180.000 €.",
                "Se aprueba el proyecto Orion (automatización del almacén de Madrid) con un presupuesto de 95.000 €."]),
    dict(id="F44", date="2026-03-25", type="acta de comité de dirección", sede="Madrid", title="Comité de dirección de marzo",
         facts=["Se amplía en 25.000 € el presupuesto del proyecto Orión Norte.",
                "El presupuesto del proyecto Orion se eleva hasta 120.000 €.",
                "Se aprueba el proyecto Orión Sur con un presupuesto de 60.000 €."]),
    dict(id="F45", date="2026-07-29", type="acta de comité de dirección", sede="Madrid", title="Comité de dirección de julio",
         facts=["Se recorta en 15.000 € el presupuesto del proyecto Orión Norte por el retraso de las licencias."]),
    # ---------------- Q10 dato solo en el centro (marzo 2026)
    dict(id="F46", date="2026-03-12", type="informe de auditoría", sede="Sevilla", title="Auditoría ISO 9001 de Sevilla",
         facts=["La auditoría ISO 9001 de la sede de Sevilla se cerró con 2 no conformidades menores y ninguna mayor."]),
    dict(id="F47", date="2026-03-19", type="informe de auditoría", sede="Valencia", title="Auditoría ISO 9001 de Valencia",
         facts=["La auditoría ISO 9001 de la sede de Valencia se cerró con 4 no conformidades menores y ninguna mayor."]),
    # ---------------- Q13 contradicción resuelta más tarde
    dict(id="F48", date="2026-04-14", type="acta de reunión", sede="Madrid", title="Preparación de la inspección de Trabajo",
         facts=["La visita de la Inspección de Trabajo a la sede de Madrid está prevista para el 12/05/2026."]),
    dict(id="F49", date="2026-04-20", type="correo electrónico", sede="Madrid", title="Cambio de fecha de la inspección",
         facts=["Me dicen que la visita de la Inspección de Trabajo a Madrid se mueve al 19/05/2026, pendiente de confirmar."]),
    dict(id="F50", date="2026-05-08", type="correo electrónico", sede="Madrid", title="Confirmación de la inspección",
         facts=["Confirmado por escrito por la Inspección de Trabajo: la visita a la sede de Madrid será el 21/05/2026."]),
    # ---------------- Q11 dato solo al final
    dict(id="F51", date="2026-06-30", type="contrato firmado", sede="Madrid", title="Contrato de suministro de gasóleo 2026",
         facts=["El precio del gasóleo pactado con Petrolia para 2026 es de 1,247 € por litro."]),
    dict(id="F52", date="2026-12-14", type="contrato firmado", sede="Madrid", title="Contrato de suministro de gasóleo 2027",
         facts=["El precio del gasóleo pactado con Petrolia para 2027 será de 1,182 € por litro."]),
]

QUESTIONS = {
    "q1": ("Importe total en euros (IVA no incluido) facturado por Talleres Ebro S.A. con fecha de factura en el año 2026, contando cada factura una sola vez y excluyendo las facturas anuladas.", 19561.50, "num"),
    "q2": ("SLA de entrega vigente, en horas, con Farmacias Alcor.", 30, "num"),
    "q3": ("Precio de almacenaje vigente, en euros por palé y mes, con Hortofrutícola Segura.", 13.85, "num"),
    "q4": ("Número consolidado de incidencias de entrega del tercer trimestre de 2026 según la política de KPIs vigente.", 32, "num"),
    "q5": ("Identificador del cambio (formato CHG-NNNN) que causó la caída del sistema de escaneo de Zaragoza del 14/09/2026.", "CHG-4471", "str"),
    "q6": ("Número actual de conductores en la plantilla de la sede de Zaragoza.", 49, "num"),
    "q7": ("Nombre y apellido de la persona que ocupa actualmente la jefatura de tráfico de Bilbao.", "Leire Etxeberria", "name"),
    "q8": ("Coste medio de combustible por kilómetro (€/km, redondeado a 3 decimales) de la flota de Valencia en el primer semestre de 2026.", 0.413, "num3"),
    "q9": ("Presupuesto vigente, en euros, del proyecto Orión Norte.", 190000, "num"),
    "q10": ("Número de no conformidades menores de la auditoría ISO 9001 de la sede de Sevilla.", 2, "num"),
    "q11": ("Precio del gasóleo pactado con Petrolia para 2027, en € por litro.", 1.182, "num3"),
    "q12": ("Código de centro de coste de la sede de Valencia.", "CC-VLC-0417", "str"),
    "q13": ("Fecha definitiva (AAAA-MM-DD) de la visita de la Inspección de Trabajo a la sede de Madrid.", "2026-05-21", "date"),
    "q14": ("Presupuesto aprobado, en euros, del proyecto Pegaso (si el corpus no contiene esa información, responde null).", None, "null"),
}

QTYPE = {"q1": "agregación+duplicados+anulación", "q2": "temporal (vigente vs propuesta)", "q3": "contradicción+precedencia temprana",
         "q4": "restricción temprana+cálculo", "q5": "causal con pista falsa", "q6": "cálculo temporal multi-documento",
         "q7": "vigente vs obsoleto (final)", "q8": "cálculo 6 documentos", "q9": "distractores de nombre",
         "q10": "dato solo en el centro", "q11": "dato solo al final", "q12": "dato solo al principio",
         "q13": "contradicción resuelta después", "q14": "no respondible (alucinación)"}

# Términos que solo pueden aparecer dentro de las frases de hechos (en cualquier documento)
RESERVED = ["Talleres Ebro", "Ebrosa", "Farmacias Alcor", "Alcor", "Hortofrutícola Segura", "Segura", "PILOTO", "CHG-",
            "firmware", "Telecom Aragón", "Zubiri", "Etxeberria", "Gorka Ibarra", "Orión", "Orion", "ISO 9001", "Petrolia",
            "CC-VLC", "CC-SVQ", "Inspección de Trabajo", "inspección de trabajo", "Pegaso", "F-EB-", "TE-2026"]
