"""Robô que clica em todos os controles da janela e anota as exceções. Rode pelo testes/robo.sh, que o isola do sistema."""
import faulthandler
import sys,os,time,traceback,threading,subprocess,re,signal,json
if os.access("/run/dbus/system_bus_socket",os.F_OK) or subprocess.run(["sudo","-n","true"],capture_output=True).returncode==0 or os.access("/home",os.W_OK):
    sys.exit("fora da caixa isolada: use testes/robo.sh")
faulthandler.dump_traceback_later(float(sys.argv[2])+12,exit=True); PAGS=sys.argv[1].split(","); LIM=float(sys.argv[2]); sys.argv=["x"]
A=os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),"otimizador-mint"); sys.path.insert(0,A); SC=A+"/otimizador-mint.sh"
erros={}; negados={}; ONDE=[""]
def guarda(t,v,tb):
    print("EXC","".join(traceback.format_exception(t,v,tb))[-900:],file=sys.stderr,flush=True)
    f=traceback.extract_tb(tb); loc=[x for x in f if A in x.filename]; k=f"{t.__name__}: {str(v)[:110]} @ {os.path.basename(loc[-1].filename)+':'+str(loc[-1].lineno)+' '+loc[-1].name if loc else '?'}"
    erros.setdefault(k,ONDE[0])
sys.excepthook=guarda; threading.excepthook=lambda a: guarda(a.exc_type,a.exc_value,a.exc_traceback)
LER=set("ps pgrep journalctl lspci lsusb nvidia-smi sensors dpkg dpkg-query findmnt lsblk df du ip xrandr xprop glxinfo vulkaninfo vainfo uname cat id udevadm ss upower systemd-analyze systemd-escape systemd-detect-virt lscpu lsmod modinfo getconf locale fc-list xset xinput hostname iwgetid gamemoded vmtouch stat ls gio file dbus-send busctl loginctl psd profile-sync-daemon snap".split())
def pode(c):
    if isinstance(c,str): return False
    c=[str(x) for x in c]; b=os.path.basename(c[0]); r=c[1:]; s=" ".join(r)
    if c[0]==SC: return "sim"
    if b=="gio": return "open" not in s
    if b in LER: return True
    if b=="systemctl": return any(x.startswith(("is-","show","list","cat","status","--failed")) for x in r) and "reboot" not in s
    if b=="xfconf-query": return not re.search(r"(^| )(-s|-n|-r|-T|--set|--reset|--create)( |$)",s)
    if b=="nmcli": return not re.search(r"\b(mod|modify|up|down|add|delete|reapply|connect)\b",s)
    if b=="iw": return "set" not in s
    if b=="ethtool": return not re.search(r"-[sKGA]\b",s)
    if b in("apt-get","apt","apt-cache","apt-mark"): return "-s" in r or b=="apt-cache" or r[:1]==["list"] or r[:1]==["showmanual"]
    if b=="flatpak": return bool(re.search(r"\b(list|info|remotes|remote-ls)\b",s))
    if b=="resolvectl": return True
    if b=="ddcutil": return "setvcp" not in s
    if b in("fwupdmgr",): return bool(re.search("get-",s))
    if b=="mintupdate-cli": return r[:1]==["list"]
    if b in("pactl","wpctl","amixer"): return not re.search(r"\b(set|load|unload|sset|play)",s)
    if b=="ping": return True
    if b=="sudo": return r in(["-n","true"],["-n","-v"])
    if b.startswith("python") and "-c" in r: return True
    return False
P=subprocess.Popen; I=P.__init__
def init(self,args,*a,**k):
    q=pode(args)
    if q=="sim": args=[args[0],"--simular"]+[x for x in args[1:] if x!="--simular"]
    elif not q:
        t=(args if isinstance(args,str) else " ".join(map(str,args))).replace(os.environ["HOME"],"~")[:110]; negados.setdefault(t,ONDE[0]); args=["true"]; k.pop("shell",None); k.pop("executable",None)
    return I(self,args,*a,**k)
P.__init__=init
for n in("kill","killpg","execv","setpriority","system"): setattr(os,n,lambda *a,n=n: negados.setdefault(f"os.{n}{a}"[:90],ONDE[0]))
import importlib.util
sp=importlib.util.spec_from_file_location("g",A+"/otimizador-mint-gui.py"); g=importlib.util.module_from_spec(sp); sp.loader.exec_module(g); g.SIMULAR=False
from gi.repository import Gtk,GLib,Gdk,Gio
_novo=Gio.Subprocess.new
class SubSim:
    @staticmethod
    def new(argv,flags): q=pode(argv); return _novo([argv[0],"--simular"]+[x for x in argv[1:] if x!="--simular"] if q=="sim" else argv if q else (negados.setdefault(" ".join(argv)[:110],ONDE[0]),["true"])[1],flags)
g.Gio=type("GioSim",(),{"__getattr__":lambda _s,n: SubSim if n=="Subprocess" else getattr(Gio,n)})()
def roda(s): GLib.timeout_add(int(s*1000),Gtk.main_quit); Gtk.main()
def filhos(x,o):
    if isinstance(x,Gtk.Container):
        for c in x.get_children(): o.append(c); filhos(c,o)
    return o
def nome(x):
    try: n=x.get_label()
    except Exception: n=None
    if not n: n=" ".join(c.get_text() for c in filhos(x,[]) if isinstance(c,Gtk.Label))[:40]
    return n or x.get_tooltip_text() or type(x).__name__
app=Gtk.Application(application_id="t.robo%d"%os.getpid()); app.register(None); g.aplicar_tema(); ONDE[0]="abrir"; w=g.Janela(app); w.show_all(); w.present(); fim=time.time()+LIM
mexidos=set(); vistos={}
def dialogos():
    for t in Gtk.Window.list_toplevels():
        if t is w or not t.get_visible() or not isinstance(t,Gtk.Window) or t.get_window_type()==Gtk.WindowType.POPUP: continue
        vistos.setdefault(t.get_title() or type(t).__name__,0); k=t.get_title() or type(t).__name__; vistos[k]+=1
        if isinstance(t,Gtk.MessageDialog): t.response(Gtk.ResponseType.YES if vistos[k]%2 else Gtk.ResponseType.NO); continue
        if isinstance(t,(Gtk.ColorChooserDialog,Gtk.FileChooserDialog)): t.response(Gtk.ResponseType.CANCEL); continue      # peças internas do GTK: clicar nelas derruba o Python
        if id(t) not in mexidos:
            mexidos.add(id(t)); antes=ONDE[0]
            for c in filhos(t,[]):
                if isinstance(c,(Gtk.Switch,)): c.set_active(not c.get_active())
                elif isinstance(c,Gtk.Button) and not isinstance(c,(Gtk.MenuButton,Gtk.ToggleButton)) and c.get_sensitive() and nome(c) not in("Cancelar","Fechar","Salvar"):
                    ONDE[0]=antes+" > "+k+" > "+nome(c); c.clicked()
            ONDE[0]=antes; continue
        if isinstance(t,Gtk.Dialog): t.response(Gtk.ResponseType.OK if vistos[k]%4==3 else Gtk.ResponseType.CANCEL)
        else: t.close()
    return True
GLib.timeout_add(350,dialogos); roda(3); feitos=0; paginas=[]
for pag in PAGS:
    if pag=="menu":
        alvo=w.hb; w._ir("inicio")
    else: w._ir(pag); alvo=w.abas.get_child_by_name(pag)
    ONDE[0]=pag; roda(3.5); paginas.append(pag); n=0
    if pag!="menu" and w.abas.get_visible_child_name()!=pag: print("NÃO ABRIU",pag,w.abas.get_visible_child_name(),w.conteudo.get_visible_child_name(),flush=True); ja=set()
    ja=set(); conta={}
    while time.time()<fim:
        print(' ',ONDE[0],round(fim-time.time()),file=sys.stderr,flush=True)
        lista=[c for c in filhos(alvo,[]) if isinstance(c,(Gtk.Button,Gtk.Switch,Gtk.ComboBox,Gtk.Scale)) and conta.get((type(c).__name__,nome(c)),0)<2 and id(c) not in ja and c.get_sensitive() and (c.get_mapped() or pag=="menu")]
        if not lista: break
        c=lista[0]; ja.add(id(c)); q=(type(c).__name__,nome(c)); conta[q]=conta.get(q,0)+1; n+=1; ONDE[0]=pag+" > "+nome(c).replace("\n"," ")[:50]
        if isinstance(c,Gtk.Switch): c.set_active(not c.get_active())
        elif isinstance(c,Gtk.ComboBox): m=c.get_model(); m and len(m)>1 and c.set_active((c.get_active()+1)%len(m))
        elif isinstance(c,Gtk.Scale): d=c.get_adjustment(); d.set_value((d.get_lower()+d.get_upper())/2)
        elif isinstance(c,Gtk.MenuButton): c.get_popover() and [x.clicked() for x in filhos(c.get_popover(),[]) if isinstance(x,Gtk.ModelButton)]
        else: c.clicked()
        roda(.25); t=time.time()
        while w.conteudo.get_visible_child_name()=="progresso" and time.time()-t<12 and time.time()<fim:
            if w.p_voltar.get_sensitive(): w.p_voltar.clicked(); roda(.3); break
            roda(.2)
        if w.conteudo.get_visible_child_name()!="progresso" and pag!="menu" and w.abas.get_visible_child_name()!=pag: w._ir(pag); roda(.2)
    print(f"{pag}: {n} controles"+("" if time.time()<fim else " (tempo acabou)"),flush=True)
roda(2); print("janelas abertas:",{k:v for k,v in vistos.items()})
for k,v in erros.items(): print("ERRO",k,"<-",v,flush=True)
print("ações bloqueadas:",len(negados)); [print("  -",k,"<-",v) for k,v in negados.items()] if "--bloqueadas" in os.environ.get("ROBO","") else None; sys.stdout.flush(); os._exit(0)
