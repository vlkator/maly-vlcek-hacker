#!/bin/bash
# Linux only, needs root and iproute2. Builds a virtual network (fake router with Telnet, SSH, UPnP and an open
# port 3389, plus a fake camera) with no route to anything outside, runs the real scan on it and removes it again.
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
S=$(mktemp -d)
cat > $S/fakerouter.py <<'PY'
import socket,threading,http.server,struct,sys
who=sys.argv[1]
def tcp(p):
    s=socket.socket();s.setsockopt(1,2,1);s.bind(('',p));s.listen(50)
    while 1:s.accept()[0].close()
for p in ([23,22] if who=='router' else [23,554]):threading.Thread(target=tcp,args=(p,),daemon=True).start()
if who!='router':threading.Event().wait()
class H(http.server.BaseHTTPRequestHandler):
    def out(s,c,b):s.send_response(c);s.send_header('Content-Length',str(len(b)));s.end_headers();s.wfile.write(b)
    def do_GET(s):s.out(200,b'<service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType><controlURL>/c</controlURL></service>')
    def do_POST(s):
        b=s.rfile.read(int(s.headers['Content-Length']))
        s.out(200,b'<NewProtocol>TCP</NewProtocol><NewExternalPort>3389</NewExternalPort><NewInternalClient>192.168.77.20</NewInternalClient>') if b'Index>0<' in b else s.out(500,b'713')
for p in (80,5000):threading.Thread(target=http.server.ThreadingHTTPServer(('',p),H).serve_forever,daemon=True).start()
u=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);u.bind(('',1900))
u.setsockopt(0,35,struct.pack('4s4s',socket.inet_aton('239.255.255.250'),socket.inet_aton('192.168.77.1')))
while 1:
    d,a=u.recvfrom(2000);u.sendto(b'HTTP/1.1 200 OK\r\nST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\nLOCATION: http://192.168.77.1:5000/d.xml\r\n\r\n',a)
PY
for n in pc router cam; do ip netns add $n; ip -n $n link set lo up; done
ip -n pc link add br0 type bridge; ip -n pc link set br0 up; ip -n pc addr add 192.168.77.5/24 dev br0
i=1; for n in router cam; do ip -n pc link add v$n type veth peer name e0 netns $n; ip -n pc link set v$n master br0 up; [ $n = router ] && a=1 || a=20; ip -n $n addr add 192.168.77.$a/24 dev e0; ip -n $n link set e0 up; done
ip -n pc route add default via 192.168.77.1
ip netns exec router python3 $S/fakerouter.py router 2>/dev/null & A=$!
ip netns exec cam python3 $S/fakerouter.py cam 2>/dev/null & B=$!
sleep 1.5
time ip netns exec pc env HOME=$S python3 "$ROOT"/skills/maly-vlcek-hacker/scripts/vlcek_hacker.py --no-game --i-own-this-network
kill $A $B; for n in pc router cam; do ip netns del $n; done
rm -r "$S"
