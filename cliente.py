import socket
import threading

HOST = "127.0.0.1"
PORT = 8889


def recibir(sock):
    while True:
        try:
            data = sock.recv(1024).decode()
            if not data:
                break
            print(data)
        except:
            break


def enviar(sock):
    while True:
        try:
            msg = input()
            sock.send(msg.encode())

            if msg.lower() == "exit":
                break
        except:
            break


client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
client.connect((HOST, PORT))

print("[CLIENTE] Conectado al servidor")

# 🔥 threads
t1 = threading.Thread(target=recibir, args=(client,))
t2 = threading.Thread(target=enviar, args=(client,))

t1.start()
t2.start()

t1.join()
t2.join()

client.close()