"""Copia los datos antiguos (colecciones "registros" y "portadas") a tu cuenta.

    registros/{id}  ->  usuarios/{uid}/registros/{id}
    portadas/{id}   ->  usuarios/{uid}/portadas/{id}

NO borra ni modifica los originales. Es seguro repetirlo: lo que ya existe en
tu cuenta se omite (no se sobrescribe).

Uso (en Cloud Shell, DESPUÉS de haber entrado una vez a la app con tu Google):
    python3 migrar.py --correo tu@gmail.com --simular   # solo muestra qué haría
    python3 migrar.py --correo tu@gmail.com             # copia de verdad
"""
import argparse
import sys


def migrar(db, uid, simular=False):
    """Copia los documentos. Devuelve un resumen con contadores."""
    cuenta = db.collection("usuarios").document(uid)
    r = {"registros_copiados": 0, "registros_omitidos": 0,
         "portadas_copiadas": 0, "portadas_omitidas": 0, "portadas_sin_registro": 0}

    for nombre in ("registros", "portadas"):
        for d in db.collection(nombre).stream():
            destino = cuenta.collection(nombre).document(d.id)
            if destino.get().exists:
                r[f"{nombre}_omitidos" if nombre == "registros" else "portadas_omitidas"] += 1
                continue
            if not simular:
                destino.set(d.to_dict())
            r[f"{nombre}_copiados" if nombre == "registros" else "portadas_copiadas"] += 1

    # Marca los registros que tienen imagen subida, para que la app la pida
    if not simular:
        for d in db.collection("portadas").stream():
            reg = cuenta.collection("registros").document(d.id)
            if reg.get().exists:
                reg.update({"portada_subida": True})
            else:
                r["portadas_sin_registro"] += 1
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    quien = p.add_mutually_exclusive_group(required=True)
    quien.add_argument("--correo", help="correo de Google con el que ya entraste a la app")
    quien.add_argument("--uid", help="uid de Firebase (si ya lo conoces)")
    p.add_argument("--simular", action="store_true", help="no escribe nada; solo cuenta")
    p.add_argument("--si", action="store_true", help="no pedir confirmación")
    a = p.parse_args()

    from google.cloud import firestore

    db = firestore.Client()
    uid = a.uid
    if a.correo:
        import firebase_admin
        from firebase_admin import auth

        firebase_admin.initialize_app(options={"projectId": db.project})
        try:
            uid = auth.get_user_by_email(a.correo).uid
        except auth.UserNotFoundError:
            sys.exit(f"No existe ninguna cuenta con {a.correo}. Abre la app y entra con Google una vez, y repite.")
    print(f"Proyecto: {db.project}\nCuenta destino: {a.correo or ''} (uid {uid})")

    if not a.simular and not a.si and input("¿Copiar los datos a esta cuenta? (s/n): ").strip().lower() != "s":
        sys.exit("Cancelado. No se copió nada.")

    resumen = migrar(db, uid, simular=a.simular)
    print("\nSIMULACIÓN (no se escribió nada):" if a.simular else "\nListo:")
    for k, v in resumen.items():
        print(f"  {k.replace('_', ' ')}: {v}")
    print("\nLos originales siguen intactos en 'registros' y 'portadas'.")


if __name__ == "__main__":
    main()
