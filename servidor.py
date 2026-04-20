import cmd
import socket
import threading
import json
from datetime import datetime, timedelta # para guardar fechas en el historial

BUFFER = 1024
DB_FILE = "database.json"

lock = threading.Lock()
# para el catalogo
CATALOGO_FILE = "catalogo.json"
catalogo_lock = threading.Lock()

# para manejar chats entre clientes y ejecutivos
cola_clientes = []
ejecutivos_disponibles = []
chat_pares = {}  # cliente_conn -> ejecutivo_conn
clientes_conectados = {}  # email -> {conn, nombre, estado}


# CARGAR BASE DE DATOS
def load_database():
    with lock:
        with open(DB_FILE, "r") as file:
            data = json.load(file)
    return data

# funciones para enviar mensajes o pedir input al cliente, con formato especial para que el cliente sepa cuando mostrar un prompt de input
def send_msg(conn, mensaje):
    conn.send(f"[MSG]{mensaje}".encode())


def send_input(conn, mensaje):
    conn.send(f"[INPUT]{mensaje}".encode())
    return conn.recv(1024).decode().strip()

# ==============================
# FUNCIÓN DE AUTENTICACIÓN
# ==============================
def authenticate(conn):

    while True:
        email = send_input(conn, "Ingrese su email (o 'exit' para salir): ")

        if email.lower() == "exit":
            return None, None, None, True

        password = send_input(conn, "Ingrese su contraseña (o 'exit' para salir): ")

        if password.lower() == "exit":
            return None, None, None, True

        data = load_database()

        if email in data["clientes"]:
            if data["clientes"][email]["password"] == password:
                nombre = data["clientes"][email]["nombre"]
                return "cliente", nombre, email, False

        if email in data["ejecutivos"]:
            if data["ejecutivos"][email]["password"] == password:
                nombre = data["ejecutivos"][email]["nombre"]
                return "ejecutivo", nombre, email, False

        send_msg(conn, "Credenciales incorrectas. Intente nuevamente.\n")


#funcion para guardar y modificar la base de datos (historial)
def save_database(data):
    with lock:
        with open(DB_FILE, "w") as file:
            json.dump(data, file, indent=2)

# función para agregar una operación al historial de un cliente
def agregar_historial(email, tipo, items, estado=None):
    data = load_database()

    nueva_op = {
        "tipo": tipo,
        "fecha": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "items": items}

    if estado:
        nueva_op["estado"] = estado

    data["clientes"][email]["historial"].append(nueva_op)

    save_database(data)

# catalogo en un archivo aparte por lo que necesita funciones aparte
def load_catalogo():
    with catalogo_lock:
        with open(CATALOGO_FILE, "r") as file:
            return json.load(file)
        
def save_catalogo(data):
    with catalogo_lock:
        with open(CATALOGO_FILE, "w") as file:
            json.dump(data, file, indent=2)

# al elegir la opcion de devolucion debemos verificar que el cliente realmente haya comprado ese producto, 
# para eso esta funcion que revisa el historial, devolviendo la cantidad neta comprada de ese producto
def cantidad_comprada(email, producto):
    data = load_database()
    historial = data["clientes"][email]["historial"]

    total = 0

    for op in historial:
        if op["tipo"] == "compra":
            for item in op["items"]:
                # ejemplo: "pikachu ex x2 (Total: $10000)"
                if producto.lower() in item.lower():
                    try:
                        # extraer cantidad después de "x"
                        parte = item.split("x")[1]
                        cantidad = int(parte.split()[0])
                        total += cantidad
                    except:
                        pass

        elif op["tipo"] == "devolucion":
            for item in op["items"]:
                if producto.lower() in item.lower():
                    try:
                        parte = item.split("x")[1]
                        cantidad = int(parte.split()[0])
                        total -= cantidad
                    except:
                        pass

    return total

# para cuando el cliente se quiera contactar un un ejecutivo, necesitamos crear un chat 
def chat(cliente_conn, ejecutivo_conn, nombre_cliente, nombre_ejecutivo, email_cliente):

    send_msg(cliente_conn, f"Conectado con ejecutivo {nombre_ejecutivo}\n")
    send_msg(ejecutivo_conn, f"Conectado con cliente {nombre_cliente}\n")

    chat_activo = True

    # =========================
    # CLIENTE
    # =========================
    def cliente_loop():
        nonlocal chat_activo

        while chat_activo:
            try:
                msg = cliente_conn.recv(1024).decode().strip()

                if not msg:
                    chat_activo = False
                    break

                if msg.lower() == "salir":
                    send_msg(cliente_conn, "Volviendo al menú...\n")
                    send_msg(ejecutivo_conn, "El cliente salió del chat.\n")
                    chat_activo = False
                    break

                # 💬 mensaje normal
                send_msg(ejecutivo_conn, f"[Cliente {nombre_cliente}]: {msg}\n")

            except:
                chat_activo = False
                break

    # =========================
    # EJECUTIVO
    # =========================
    def ejecutivo_loop():
        nonlocal chat_activo

        while chat_activo:
            try:
                msg = ejecutivo_conn.recv(1024).decode().strip()

                if not msg:
                    chat_activo = False
                    break

                # 🔥 COMANDOS DEL EJECUTIVO
                if msg.startswith(":"):

                    # 📜 HISTORIAL RESUMIDO
                    if msg == ":history":
                        data = load_database()
                        historial = data["clientes"][email_cliente]["historial"]

                        texto = "Historial (resumido):\n"
                        for op in historial:
                            texto += f"- {op['tipo']} ({op['fecha']})\n"

                        send_msg(ejecutivo_conn, texto)

                    # 📊 HISTORIAL COMPLETO
                    elif msg == ":operations":
                        data = load_database()
                        historial = data["clientes"][email_cliente]["historial"]

                        texto = "Historial completo:\n"
                        for op in historial:
                            texto += f"\n- {op['tipo']} ({op['fecha']})\n"
                            for item in op["items"]:
                                texto += f"  * {item}\n"

                        send_msg(ejecutivo_conn, texto)

                    # 📦 CATÁLOGO
                    elif msg == ":catalogue":
                        catalogo = load_catalogo()

                        texto = "📦 Catálogo:\n\n"
                        for nombre, info in catalogo.items():
                            texto += f"- {nombre}\n"
                            texto += f"  Precio: ${info['precio']}\n"
                            texto += f"  Stock: {info['stock']}\n\n"

                        send_msg(ejecutivo_conn, texto)

                    # ❌ DESCONECTAR CHAT
                    elif msg in [":disconnect", ":exit"]:
                        send_msg(ejecutivo_conn, "Volviendo al menú...\n")
                        send_msg(cliente_conn, "El ejecutivo terminó el chat.\n")
                        chat_activo = False
                        break

                    else:
                        send_msg(ejecutivo_conn, "Comando inválido.\n")

                # 💬 MENSAJE NORMAL
                else:
                    send_msg(cliente_conn, f"[Ejecutivo {nombre_ejecutivo}]: {msg}\n")

            except:
                chat_activo = False
                break

    # =========================
    # THREADS
    # =========================
    t1 = threading.Thread(target=cliente_loop)
    t2 = threading.Thread(target=ejecutivo_loop)

    t1.start()
    t2.start()

    # 🔥 ESPERA CONTROLADA (NO CPU 100%)
    while chat_activo:
        pass

    t1.join()
    t2.join()

    # =========================
    # SALIDA LIMPIA
    # =========================
    send_msg(cliente_conn, "\n--- Volviendo al menú principal ---\n")
    send_msg(ejecutivo_conn, "\n--- Volviendo a comandos ---\n")

    print(f"[SERVIDOR] Chat terminado entre {nombre_cliente} y {nombre_ejecutivo}")


# =================================================================================
# FUNCIÓN CLIENTE
# =================================================================================
def handle_cliente(conn, nombre, email):
    print(f"[SERVIDOR] Cliente {nombre} ha iniciado sesión.")

    while True:
        # 📋 MENÚ
        menu = f"""
Asistente: ¡Bienvenido {nombre}! ¿En qué te podemos ayudar?
[1] Cambio de contraseña.
[2] Historial de operaciones.
[3] Catálogo de productos / Comprar productos.
[4] Solicitar devolución.
[5] Confirmar envío.
[6] Contactarse con un ejecutivo.
[7] Salir
Ingrese un número: """

        # ✅ enviar menú + recibir opción (TODO en una sola línea)
        option = send_input(conn, menu)

        if not option:
            break

        # 🔐 OPCIÓN 1: Cambiar contraseña ------------------------------------------------------------------------------------------------------------------
        if option == "1":
            data = load_database()

            # Pedir contraseña actual
            current_pass = send_input(conn, "Ingrese su contraseña actual: ")

            # Verificar contraseña
            if data["clientes"][email]["password"] != current_pass:
                send_msg(conn, "Contraseña incorrecta.\n")
                continue

            # Pedir nueva contraseña
            new_pass = send_input(conn, "Ingrese su nueva contraseña: ")

            # Confirmar contraseña
            confirm_pass = send_input(conn, "Confirme su nueva contraseña: ")

            if new_pass != confirm_pass:
                send_msg(conn, "Las contraseñas no coinciden.\n")
                continue

            # Guardar nueva contraseña
            data["clientes"][email]["password"] = confirm_pass
            save_database(data)

            # Confirmación al cliente
            send_msg(conn, "Contraseña cambiada exitosamente.\n")

            # Log en servidor
            print(f"[SERVIDOR] Cliente {nombre} cambió su contraseña")

            # Guardar en historial
            agregar_historial(
                email,
                "cambio contrasena",
                ["Contraseña actualizada"]
            )

        # OPCIÓN 2: HISTORIAL --------------------------------------------------------------------------------------------------------------------
        elif option == "2":
            data = load_database()
            historial = data["clientes"][email]["historial"]

            if not historial:
                send_msg(conn, "No tienes operaciones registradas.\n")
                continue

            ahora = datetime.now()
            hace_un_ano = ahora - timedelta(days=365)

            respuesta = "Asistente: Historial del último año:\n"
            hay_datos = False

            for op in historial:
                # Convertir string a fecha
                fecha_op = datetime.strptime(op["fecha"], "%d/%m/%Y %H:%M")

                # Filtrar último año
                if fecha_op >= hace_un_ano:
                    hay_datos = True

                    respuesta += f"\n- {op['tipo']} ({op['fecha']})\n"

                    for item in op["items"]:
                        respuesta += f"  * {item}\n"

            if not hay_datos:
                respuesta += "No tienes operaciones en el último año.\n"

            # ✅ enviar resultado
            send_msg(conn, respuesta)


        # OPCIÓN 3: Catálogo y compra --------------------------------------------------------------------------------------------------------------------
        elif option == "3":
            print(f"[SERVIDOR] Cliente {nombre} accedió al catalogo")
            agregar_historial(email, "consulta catalogo", ["Consultó el catálogo de productos"])

            page_size = 2
            page = 0

            while True:
                catalogo = load_catalogo()
                productos = list(catalogo.items())
                total_pages = (len(productos) + page_size - 1) // page_size

                inicio = page * page_size
                fin = inicio + page_size
                pagina_actual = productos[inicio:fin]

                mensaje = f"\n📦 Catálogo (Página {page + 1}/{total_pages})\n\n"

                for nombre_prod, info in pagina_actual:
                    mensaje += f"- {nombre_prod}\n"
                    mensaje += f"  Precio: ${info['precio']}\n"
                    mensaje += f"  Stock: {info['stock']}\n\n"

                mensaje += """
        Para comprar escribe:
        comprar nombre_producto

        Comandos:
        [n] siguiente | [p] anterior | [b] volver
        """

                # 🔑 INPUT PRINCIPAL DEL CATÁLOGO
                cmd = send_input(conn, mensaje).lower()

                # 🛒 COMPRA
                if cmd.startswith("comprar "):
                    nombre_producto_input = cmd.replace("comprar ", "").strip()

                    catalogo = load_catalogo()

                    # 🔍 buscar producto (case insensitive)
                    producto_real = None
                    for nombre_real in catalogo:
                        if nombre_real.lower() == nombre_producto_input:
                            producto_real = nombre_real
                            break

                    if not producto_real:
                        send_msg(conn, "Producto no existe.\n")
                        continue

                    stock = catalogo[producto_real]["stock"]

                    # pedir cantidad
                    cantidad_str = send_input(conn, f"Stock actual: {stock}. ¿Cuántos quieres comprar? ")

                    try:
                        cantidad = int(cantidad_str)
                    except:
                        send_msg(conn, "Cantidad inválida.\n")
                        continue

                    if cantidad <= 0:
                        send_msg(conn, "Cantidad inválida.\n")
                        continue

                    if cantidad > stock:
                        send_msg(conn, "No hay suficiente stock.\n")
                        continue

                    # actualizar stock
                    catalogo[producto_real]["stock"] -= cantidad
                    save_catalogo(catalogo)

                    # calcular total
                    precio = catalogo[producto_real]["precio"]
                    total = precio * cantidad

                    # guardar historial
                    agregar_historial(
                        email,
                        "compra",
                        [f"{producto_real} x{cantidad} (Total: ${total})"],
                        estado="pendiente"
                    )

                    send_msg(conn, "Compra realizada con éxito ✅\n")
                    print(f"[SERVIDOR] {nombre} compró {cantidad} de {producto_real}")

                    continue

                # ▶ SIGUIENTE
                elif cmd == "n":
                    if page < total_pages - 1:
                        page += 1
                    else:
                        send_msg(conn, "Ya estás en la última página.\n")

                # ◀ ANTERIOR
                elif cmd == "p":
                    if page > 0:
                        page -= 1
                    else:
                        send_msg(conn, "Ya estás en la primera página.\n")

                # 🔙 VOLVER
                elif cmd == "b":
                    break

                else:
                    send_msg(conn, "Comando inválido.\n")
            


        # 🔄 OPCIÓN 4: Solicitar devolución --------------------------------------------------------------------------------------------------------------------
        elif option == "4":
            print(f"[SERVIDOR] Cliente {nombre} solicitó devolución")

            catalogo = load_catalogo()

            # 📦 pedir producto
            producto_input = send_input(conn, "Ingrese el nombre del producto a devolver:\n")

            # 🔍 buscar producto real (case insensitive)
            producto_encontrado = None
            for nombre_real in catalogo:
                if nombre_real.lower() == producto_input.lower():
                    producto_encontrado = nombre_real
                    break

            if not producto_encontrado:
                send_msg(conn, "Producto no existe.\n")
                continue

            # 🔢 pedir cantidad
            cantidad_str = send_input(conn, "¿Cuántos deseas devolver?\n")

            try:
                cantidad = int(cantidad_str)
            except:
                send_msg(conn, "Cantidad inválida.\n")
                continue

            if cantidad <= 0:
                send_msg(conn, "Cantidad inválida.\n")
                continue

            # 🔍 VALIDACIÓN DE HISTORIAL
            disponible = cantidad_comprada(email, producto_encontrado)

            if disponible < cantidad:
                send_msg(conn, f"No puedes devolver más de lo que compraste. Disponible: {disponible}\n")
                continue

            # 📦 actualizar stock
            catalogo[producto_encontrado]["stock"] += cantidad
            save_catalogo(catalogo)

            # 🧾 guardar historial
            agregar_historial(
                email,
                "devolucion",
                [f"{producto_encontrado} x{cantidad} (Devuelto)"]
            )

            # ✅ confirmación
            send_msg(conn, "Devolución realizada con éxito ✅\n")

            print(f"[SERVIDOR] {nombre} devolvió {cantidad} de {producto_encontrado}")



        # OPCIÓN 5: Confirmar envío --------------------------------------------------------------------------------------------------------------------
        elif option == "5":
            print(f"[SERVIDOR] Cliente {nombre} quiere confirmar envío")

            data = load_database()
            historial = data["clientes"][email]["historial"]

            # 🔍 buscar compras pendientes
            pendientes = []

            for i, op in enumerate(historial):
                if op["tipo"] == "compra" and op.get("estado") == "pendiente":
                    pendientes.append((i, op))

            if not pendientes:
                send_msg(conn, "No tienes compras pendientes por confirmar.\n")
                continue

            # 📋 mostrar lista y pedir opción
            mensaje = "Compras pendientes:\n"

            for idx, (i, op) in enumerate(pendientes):
                mensaje += f"[{idx}] {op['items'][0]} ({op['fecha']})\n"

            mensaje += "\nSeleccione el número a confirmar (o 'b' para volver): "

            choice = send_input(conn, mensaje)

            if choice.lower() == "b":
                continue

            try:
                choice = int(choice)
                index_real = pendientes[choice][0]
            except:
                send_msg(conn, "Opción inválida.\n")
                continue

            # actualizar estado
            historial[index_real]["estado"] = "recibido"
            save_database(data)
            agregar_historial(email, "confirmacion envio", [f"Confirmó recepción de {historial[index_real]['items'][0]}"])

            send_msg(conn, "Envío confirmado exitosamente ✅\n")
            print(f"[SERVIDOR] Cliente {nombre} confirmó recepción de producto")


        # OPCIÓN 6 hablar con un admin --------------------------------------------------------------------------------------------------------------------
        elif option == "6":
            print(f"[SERVIDOR] {nombre} solicitó hablar con ejecutivo")

            send_msg(conn, "Buscando ejecutivo disponible... (escribe 'salir' para cancelar)\n")

            agregar_historial(email, "conexion ejecutivo", ["Solicitó conexión con ejecutivo"])

            # agregar cliente a la cola
            cola_clientes.append((conn, nombre, email))

            esperando = True

            while esperando:
                try:
                    conn.settimeout(1.0)  # ⏱️ evita bloqueo infinito

                    msg = conn.recv(1024).decode().strip()

                    if msg.lower() == "salir":
                        send_msg(conn, "Solicitud cancelada.\n")
                        cola_clientes.remove((conn, nombre, email))
                        esperando = False
                        break

                except socket.timeout:
                    pass  # normal, seguimos esperando

                except:
                    esperando = False
                    break

                # 🔥 si hay ejecutivo disponible
                if ejecutivos_disponibles:
                    ejecutivo_conn, nombre_ejecutivo, email_ejecutivo = ejecutivos_disponibles.pop(0)

                    print(f"[SERVIDOR] {nombre} conectado con {nombre_ejecutivo}")

                    # 🔥 IMPORTANTE: sacar de la cola
                    if (conn, nombre, email) in cola_clientes:
                        cola_clientes.remove((conn, nombre, email))

                    chat(conn, ejecutivo_conn, nombre, nombre_ejecutivo)

                    esperando = False
                    break

            # 🔥 al salir del chat vuelve automáticamente al menú
            if (conn, nombre, email) in clientes_conectados:
                clientes_conectados.remove((conn, nombre, email))
            continue

        # Opcion 7: SALIR-----------------+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'+´¿'
        elif option == "7":
            conn.send("Saliendo...\n".encode())
            print(f"[SERVIDOR] Cliente {nombre} se desconectó")
            break

        else:
            conn.send("Opción inválida\n".encode())

    conn.close()


# mas funciones para manejar ejecutivos y chats con clientes, y la función principal de conexión que deriva a cliente o ejecutivo según corresponda
def get_historial(email):
    data = load_database()
    return data["clientes"][email]["historial"]

# ==============================
# FUNCIÓN EJECUTIVO
# ==============================

def handle_ejecutivo(conn, nombre, email):
    global cola_clientes

    print(f"[SERVIDOR] Ejecutivo {nombre} conectado")

    send_msg(conn, f"Hola {nombre}, has iniciado sesión como ejecutivo.\n")

    cliente_actual = None  #  importante 

    while True:

        
        # MODO ESPERA (sin cliente)
        
        if cliente_actual is None:

            comando = send_input(conn, "\nComandos disponibles: :status | :connect | :exit\n>> ")

            #  STATUS -> mostrar cantidad de clientes en espera + sus nombres y emails
            if comando == ":status":
                total_clientes = len(clientes_conectados)

                # clientes en cola
                en_espera = len(cola_clientes)

                mensaje = "📊 ESTADO DEL SISTEMA\n\n"
                mensaje += f"👥 Clientes conectados: {total_clientes}\n"
                mensaje += f"📨 Solicitudes de ejecutivos: {en_espera}\n\n"

                # detalle de cola
                if en_espera > 0:
                    mensaje += "🕒 Clientes esperando atención:\n"
                    for _, nombre_cliente, email_cliente in cola_clientes:
                        mensaje += f"- {nombre_cliente} ({email_cliente})\n"

                send_msg(conn, mensaje)

            #  CONNECT -> conectar con el primer cliente en la cola (si es que hay) y pasar a modo chat
            elif comando == ":connect":
                if not cola_clientes:
                    send_msg(conn, "No hay clientes en espera.\n")
                    continue

                # sacar cliente de la cola
                cliente_conn, nombre_cliente, email_cliente = cola_clientes.pop(0) # elimina el primer cliente de la cola

                print(f"[SERVIDOR] {nombre} conectado con {nombre_cliente}")
                chat(cliente_conn, conn, nombre_cliente, nombre, email_cliente) # inicia el chat
                cliente_actual = None  # vuelve a modo espera

                send_msg(conn, f"Conectado con {nombre_cliente}\n")
                send_msg(cliente_conn, f"Un ejecutivo te está atendiendo: {nombre}\n")

                print(f"[SERVIDOR] {nombre} conectado con {nombre_cliente}")

            elif comando == ":operations":
                historial = get_historial(email_cliente)

                if not historial:
                    send_msg(conn, "El cliente no tiene operaciones.\n")
                    return

                mensaje = "📊 HISTORIAL COMPLETO DEL CLIENTE:\n\n"

                for op in historial:
                    mensaje += f"- {op['tipo']} ({op['fecha']})\n"
                    for item in op["items"]:
                        mensaje += f"   • {item}\n"
                    mensaje += "\n"

                send_msg(conn, mensaje)

            elif comando == ":details":
                if not clientes_conectados:
                    send_msg(conn, "No hay clientes conectados.\n")
                    continue

                mensaje = "👥 DETALLE DE CLIENTES\n\n"

                for email_cliente, info in clientes_conectados.items():
                    nombre_cliente = info["nombre"]
                    estado = info["estado"]

                    mensaje += f"- {nombre_cliente} ({email_cliente})\n"
                    mensaje += f"  Estado: {estado}\n\n"

                send_msg(conn, mensaje)

            elif comando == ":history":

                historial = get_historial(email_cliente)

                if not historial:
                    send_msg(conn, "No hay historial.\n")
                    return

                tipos_validos = [
                    "cambio contrasena",
                    "consulta catalogo",
                    "compra",
                    "devolucion",
                    "confirmacion envio",
                    "conexion ejecutivo"
                ]

                mensaje = "HISTORIAL RELEVANTE DEL CLIENTE:\n\n"

                for op in historial:
                    if op["tipo"] in tipos_validos:
                        mensaje += f"- {op['tipo']} ({op['fecha']})\n"
                        for item in op["items"]:
                            mensaje += f"   • {item}\n"
                        mensaje += "\n"

                send_msg(conn, mensaje)

            # comando para mostrar el catalogo completo al ejecutivo
            elif cmd == ":catalogue":
                catalogo = load_catalogo()

                if not catalogo:
                    send_msg(conn, "El catálogo está vacío.\n")
                    continue

                mensaje = "📦 CATÁLOGO COMPLETO\n\n"

                for nombre, info in catalogo.items():
                    mensaje += f"- {nombre}\n"
                    mensaje += f"  Precio: ${info['precio']}\n"
                    mensaje += f"  Stock: {info['stock']}\n\n"

                send_msg(conn, mensaje)

            #  EXIT -> desconectar ejecutivo (solo si no está en medio de un chat) y cerrar conexión
            elif comando == ":exit":
                send_msg(conn, "Desconectando ejecutivo...\n")
                print(f"[SERVIDOR] Ejecutivo {nombre} desconectado")
                break

            else:
                send_msg(conn, "Comando inválido.\n")

        
        # MODO CHAT (con cliente)
        
        else:
            cliente_conn, nombre_cliente, email_cliente = cliente_actual

            comando = send_input(conn, "")

            #  desconectar cliente
            if comando == ":disconnect":
                send_msg(conn, f"Cliente {nombre_cliente} desconectado.\n")
                send_msg(cliente_conn, "El ejecutivo terminó la conversación.\n")

                print(f"[SERVIDOR] {nombre} terminó chat con {nombre_cliente}")

                cliente_actual = None
                continue

            # 💬 mensaje normal → enviarlo al cliente
            else:
                try:
                    send_msg(cliente_conn, f"[Ejecutivo {nombre}]: {comando}\n")
                except:
                    send_msg(conn, "Error enviando mensaje al cliente.\n")
                    cliente_actual = None

    conn.close()


# ==============================
# FUNCIÓN PRINCIPAL POR CONEXIÓN
# ==============================
def handle_connection(conn, addr):
    global clientes_conectados

    print(f"[SERVIDOR] Conexión desde {addr}")

    try:
        # 🔐 Autenticación
        user_type, nombre, email, exit_flag = authenticate(conn)

        # ❌ Si el usuario escribió exit
        if exit_flag:
            send_msg(conn, "Conexión cerrada.\n")
            conn.close()
            print(f"[SERVIDOR] Usuario salió antes de autenticarse {addr}")
            return

        # ✅ Login exitoso
        print(f"[SERVIDOR] {user_type} {nombre} conectado")

        # ==============================
        # 👤 CLIENTE
        # ==============================
        if user_type == "cliente":

            # 🔥 registrar cliente conectado
            clientes_conectados[email] = {
                "conn": conn,
                "nombre": nombre,
                "estado": "en_menu"
            }

            try:
                handle_cliente(conn, nombre, email)
            finally:
                # 🔥 SIEMPRE eliminar (aunque haya error)
                clientes_conectados.pop(email, None)
                print(f"[SERVIDOR] Cliente {nombre} desconectado")

        # ==============================
        # 👨‍💼 EJECUTIVO
        # ==============================
        elif user_type == "ejecutivo":

            try:
                handle_ejecutivo(conn, nombre, email)
            finally:
                print(f"[SERVIDOR] Ejecutivo {nombre} desconectado")

    except Exception as e:
        print(f"[ERROR] {e}")

    finally:
        # 🔥 asegurar cierre de conexión SIEMPRE
        conn.close()



HOST = "127.0.0.1"
PORT = 8889


if __name__ == "__main__":
    # Crear socket TCP
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    # Asociar IP y puerto
    server.bind((HOST, PORT))

    # Escuchar conexiones (hasta 10 en cola)
    server.listen(10)

    print(f"[SERVIDOR] Escuchando en {HOST}:{PORT}")

    while True:
        # Aceptar cliente
        conn, addr = server.accept()

        print(f"[SERVIDOR] Nueva conexión desde {addr}")

        # Crear hilo para manejar ese cliente
        client_thread = threading.Thread(
            target=handle_connection,  # 🔥 tu nueva función
            args=(conn, addr)
        )
        client_thread.start()


