import brotli
import os
import struct
import sys
import time
import shutil
import subprocess
import ctypes
import threading
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext

IMAGE_BASE = 0x140000000

VALID_OBJ = "{valid:!0,reason:null,expires_at:null,has_token:!0}"

NEEDLE_CHECK = (
    'try{const o=await le("check_license");'
    "return Kb.set(o),!o.valid&&o.reason&&o.reason!==\"no_key\"&&QC.set(yJ(o.reason)),o}"
).encode("utf-8")
NEEDLE_REDEEM = (
    'const e=await le("redeem_key",{key:o.trim()});return Kb.set(e),e.valid}'
).encode("utf-8")

REPL_CHECK = (
    "try{const o=%s;return Kb.set(o),o}" % VALID_OBJ
).encode("utf-8")
REPL_REDEEM = (
    "return Kb.set(%s),!0}" % VALID_OBJ
).encode("utf-8")

PATCH_MARKERS = [
    b"try{const o={valid:!0",
    b"{valid:!0,reason:null,expires_at:null,has_token:!0}",
    b"Kb.set({valid:!0,reason:null,expires_at:null,has_token:!0}",
    b"return Kb.set({valid:!0,reason:null,expires_at:null,has_token:!0}),!0}",
]

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

def elevate():
    if not is_admin():
        script = os.path.abspath(sys.argv[0])
        params = f'"{script}"'
        
        pythonw_path = sys.executable.replace("python.exe", "pythonw.exe")
        
        try:
            ret = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", pythonw_path, params, None, 1
            )
            
            if ret <= 32:
                ret = ctypes.windll.shell32.ShellExecuteW(
                    None, "runas", sys.executable, params, None, 1
                )
                
            if ret <= 32:
                ctypes.windll.user32.MessageBoxW(
                    0, 
                    "Échec de l'élévation des privilèges.\n"
                    "Veuillez exécuter le script en tant qu'administrateur.", 
                    "Erreur", 
                    0x10
                )
        except Exception as e:
            ctypes.windll.user32.MessageBoxW(
                0, f"Erreur: {str(e)}", "Erreur", 0x10
            )
        
        sys.exit()

def find_js_paths_improved(data):
    """Trouve tous les chemins JS possibles dans les données"""
    paths_found = []
    
    # Chercher le motif "/_app/"
    pattern = b"/_app/"
    pos = 0
    
    while True:
        pos = data.find(pattern, pos)
        if pos == -1:
            break
        
        # Extraire le chemin complet (jusqu'à un caractère non-imprimable)
        end = pos
        while end < len(data):
            byte = data[end]
            # Arrêter aux caractères non-imprimables ou fin de chaîne
            if byte < 32 or byte > 126:
                break
            end += 1
        
        if end > pos + len(pattern):
            path = data[pos:end].decode('ascii', errors='ignore')
            if path not in paths_found and '.js' in path:
                paths_found.append(path)
        
        pos += 1
    
    return paths_found

def extract_strings_from_binary(data, min_length=30):
    """Extrait toutes les chaînes ASCII d'un binaire"""
    strings = []
    current = []
    
    for i, byte in enumerate(data):
        if 32 <= byte <= 126:  # ASCII imprimable
            current.append(chr(byte))
        else:
            if len(current) >= min_length:
                s = ''.join(current)
                if '/_app/' in s or 'immutable' in s or 'chunks' in s:
                    strings.append(s)
            current = []
    
    if len(current) >= min_length:
        s = ''.join(current)
        if '/_app/' in s or 'immutable' in s or 'chunks' in s:
            strings.append(s)
    
    return strings

class MadiumPatcherApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Madium Tool")
        self.root.geometry("620x580")
        self.root.resizable(False, False)
        
        self.center_window()
        
        style = ttk.Style()
        style.theme_use('clam')
        
        self.main_frame = ttk.Frame(root, padding="20")
        self.main_frame.pack(fill=tk.BOTH, expand=True)
        
        title = ttk.Label(self.main_frame, text="Madium Tool", font=('Segoe UI', 16, 'bold'))
        title.pack(pady=(0, 5))
        
        admin_text = "✓ Administrateur" if is_admin() else "⚠ Mode limité"
        self.admin_label = ttk.Label(self.main_frame, text=admin_text, font=('Segoe UI', 9))
        self.admin_label.pack(pady=(0, 15))
        
        info_frame = ttk.LabelFrame(self.main_frame, text="Statut de l'application", padding="10")
        info_frame.pack(fill=tk.X, pady=(0, 15))
        
        self.path_label = ttk.Label(info_frame, text="Emplacement: Non trouvé", font=('Segoe UI', 9))
        self.path_label.pack(anchor=tk.W)
        
        self.status_label = ttk.Label(info_frame, text="Statut: Inconnu", font=('Segoe UI', 9, 'bold'))
        self.status_label.pack(anchor=tk.W, pady=(5, 0))
        
        btn_frame = ttk.Frame(self.main_frame)
        btn_frame.pack(pady=10)
        
        self.patch_btn = ttk.Button(btn_frame, text="Patcher Madium", command=self.patch_thread, width=20)
        self.patch_btn.pack(side=tk.LEFT, padx=5)
        
        self.restore_btn = ttk.Button(btn_frame, text="Restaurer", command=self.restore_thread, width=20)
        self.restore_btn.pack(side=tk.LEFT, padx=5)
        
        self.refresh_btn = ttk.Button(btn_frame, text="Actualiser", command=self.refresh_status, width=15)
        self.refresh_btn.pack(side=tk.LEFT, padx=5)
        
        log_frame = ttk.LabelFrame(self.main_frame, text="Journal", padding="5")
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=15, font=('Consolas', 9), wrap=tk.WORD)
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        self.progress = ttk.Progressbar(self.main_frame, mode='indeterminate')
        self.progress.pack(fill=tk.X, pady=(10, 0))
        
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_status()
    
    def center_window(self):
        self.root.update_idletasks()
        width = 620
        height = 580
        x = (self.root.winfo_screenwidth() // 2) - (width // 2)
        y = (self.root.winfo_screenheight() // 2) - (height // 2)
        self.root.geometry(f'{width}x{height}+{x}+{y}')
    
    def log(self, message):
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.root.update_idletasks()
    
    def set_status(self, text, color="black"):
        self.status_label.config(text=text, foreground=color)
    
    def refresh_status(self):
        exe = get_exe_path()
        if exe and os.path.exists(exe):
            self.path_label.config(text=f"Emplacement: {exe}")
            if is_patched(exe):
                self.set_status("Statut: PATCHÉ", "green")
            else:
                self.set_status("Statut: NON PATCHÉ", "red")
        else:
            self.path_label.config(text="Emplacement: Non trouvé")
            self.set_status("Statut: Non trouvé", "orange")
        self.root.update_idletasks()
    
    def patch_thread(self):
        thread = threading.Thread(target=self.patch)
        thread.daemon = True
        thread.start()
    
    def restore_thread(self):
        thread = threading.Thread(target=self.restore)
        thread.daemon = True
        thread.start()
    
    def set_buttons(self, enabled):
        state = tk.NORMAL if enabled else tk.DISABLED
        self.patch_btn.config(state=state)
        self.restore_btn.config(state=state)
        self.refresh_btn.config(state=state)
        self.root.update_idletasks()
    
    def patch(self):
        self.set_buttons(False)
        self.progress.start(10)
        self.log("=" * 50)
        self.log(">>> PATCHAGE EN COURS...")
        
        try:
            result = patch_madium(self.log)
            if result:
                self.log(">>> SUCCÈS: Madium a été patché!")
                self.log(">>> Lancement de Madium...")
                exe = get_exe_path()
                if exe:
                    os.startfile(exe)
            else:
                self.log(">>> ERREUR: Le patch a échoué")
        except Exception as e:
            self.log(f">>> ERREUR: {e}")
        
        self.progress.stop()
        self.refresh_status()
        self.set_buttons(True)
        self.log("=" * 50)
    
    def restore(self):
        self.set_buttons(False)
        self.progress.start(10)
        self.log("=" * 50)
        self.log(">>> RESTAURATION...")
        
        try:
            result = remove_patch(self.log)
            if result:
                self.log(">>> SUCCÈS: Original restauré!")
            else:
                self.log(">>> ERREUR: La restauration a échoué")
        except Exception as e:
            self.log(f">>> ERREUR: {e}")
        
        self.progress.stop()
        self.refresh_status()
        self.set_buttons(True)
        self.log("=" * 50)
    
    def on_close(self):
        if messagebox.askokcancel("Quitter", "Voulez-vous vraiment quitter?"):
            self.root.destroy()

def pe_info(data):
    e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
    assert data[e_lfanew:e_lfanew + 4] == b"PE\x00\x00", "not a PE file"
    num = struct.unpack_from("<H", data, e_lfanew + 6)[0]
    opt_size = struct.unpack_from("<H", data, e_lfanew + 20)[0]
    opt = e_lfanew + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    if magic == 0x20B:
        base = struct.unpack_from("<Q", data, opt + 0x18)[0]
    else:
        base = struct.unpack_from("<I", data, opt + 0x1C)[0]
    start = opt + opt_size
    secs = []
    for i in range(num):
        off = start + i * 40
        vsize = struct.unpack_from("<I", data, off + 8)[0]
        vaddr = struct.unpack_from("<I", data, off + 12)[0]
        rsize = struct.unpack_from("<I", data, off + 16)[0]
        roff = struct.unpack_from("<I", data, off + 20)[0]
        secs.append((base + vaddr, roff, max(vsize, rsize)))
    return base, secs

def off_to_va(off, secs):
    for sva, roff, ssize in secs:
        if roff <= off < roff + ssize:
            return sva + (off - roff)
    return None

def kill_all_madium_processes():
    processes_to_kill = [
        "Madium.exe",
        "msedgewebview2.exe",
        "WebView2.exe",
        "MicrosoftEdgeWebView2.exe"
    ]
    
    for proc in processes_to_kill:
        subprocess.run(f"taskkill /F /IM {proc} 2>nul", shell=True, capture_output=True)
    
    time.sleep(2)

def get_exe_path():
    locations = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Madium", "Bin", "Madium.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Madium", "Madium.exe"),
        r"C:\Program Files\Madium\Madium.exe",
        r"C:\Program Files (x86)\Madium\Madium.exe",
    ]
    for loc in locations:
        if os.path.exists(loc):
            return loc
    return None

def is_patched(filepath):
    try:
        with open(filepath, "rb") as f:
            data = f.read()
        for marker in PATCH_MARKERS:
            if marker in data:
                return True
        return False
    except:
        return False

def patch_madium(log_func):
    exe = get_exe_path()
    if not exe or not os.path.exists(exe):
        log_func(">>> ERREUR: Madium.exe introuvable!")
        return False
    
    if is_patched(exe):
        log_func(">>> Déjà patché!")
        return True
    
    kill_all_madium_processes()
    log_func(">>> Fermeture des processus...")
    
    try:
        with open(exe, "rb") as f:
            data = bytearray(f.read())
    except Exception as e:
        log_func(f">>> ERREUR: Lecture impossible: {e}")
        return False
    
    # Extraire les chaînes intéressantes
    log_func(">>> Analyse du fichier binaire...")
    strings = extract_strings_from_binary(bytes(data))
    
    if not strings:
        log_func(">>> ERREUR: Aucune chaîne JS trouvée!")
        return False
    
    # Filtrer pour trouver les chemins complets
    js_paths = []
    for s in strings:
        # Chercher les chemins complets dans la chaîne
        if '/_app/' in s:
            # Extraire le chemin
            start = s.find('/_app/')
            # Chercher la fin du chemin (fichier .js)
            end = s.find('.js', start)
            if end != -1:
                path = s[start:end+3]  # +3 pour inclure .js
                if path not in js_paths:
                    js_paths.append(path)
    
    log_func(f">>> {len(js_paths)} chemins JS trouvés")
    
    # Essayer chaque chemin
    for js_path in js_paths:
        log_func(f">>> Essai avec: {js_path[:80]}...")
        path_bytes = js_path.encode("utf-8")
        
        idx = data.find(path_bytes)
        if idx < 0:
            log_func("    Chemin non trouvé dans les données")
            continue
        
        log_func(f"    Trouvé à l'offset: {idx}")
        
        try:
            _, secs = pe_info(data)
            path_va = off_to_va(idx, secs)
            if path_va is None:
                log_func("    Impossible de convertir en VA")
                continue
            
            log_func(f"    VA: {hex(path_va)}")
            
            blob_off = idx + len(path_bytes)
            
            # Chercher l'entrée dans la table des assets
            ent = struct.pack("<QQ", path_va, len(path_bytes))
            eidx = data.find(ent)
            
            if eidx < 0:
                # Essayer avec différents offsets
                for offset in range(-20, 21):
                    test_va = path_va + offset
                    ent = struct.pack("<QQ", test_va, len(path_bytes))
                    eidx = data.find(ent)
                    if eidx >= 0:
                        path_va = test_va
                        log_func(f"    VA ajustée: {hex(path_va)}")
                        break
            
            if eidx < 0:
                log_func("    Table des assets introuvable")
                continue
            
            log_func(f"    Entrée table assets trouvée à: {eidx}")
            
            data_len = struct.unpack_from("<Q", data, eidx + 24)[0]
            log_func(f"    Taille des données: {data_len} octets")
            
            if data_len == 0 or data_len > len(data):
                log_func("    Taille invalide")
                continue
            
            blob = bytes(data[blob_off:blob_off + data_len])
            try:
                js = brotli.decompress(blob)
                log_func(f"    Décompression réussie: {len(js)} octets")
            except Exception as e:
                log_func(f"    Échec de décompression: {e}")
                continue
            
            has_check = NEEDLE_CHECK in js
            has_redeem = NEEDLE_REDEEM in js
            
            if not has_check and not has_redeem:
                log_func("    Motifs de licence non trouvés")
                continue
            
            log_func(">>> Application des patches...")
            if has_check:
                js = js.replace(NEEDLE_CHECK, REPL_CHECK, 1)
                log_func("    Patch check_license appliqué")
            if has_redeem:
                js = js.replace(NEEDLE_REDEEM, REPL_REDEEM, 1)
                log_func("    Patch redeem_key appliqué")
            
            new_blob = brotli.compress(js, quality=11)
            if len(new_blob) > data_len:
                log_func("    ERREUR: Fichier patché trop grand")
                continue
            
            log_func(f"    Nouvelle taille: {len(new_blob)} octets")
            
            backup_path = exe + ".bak"
            if not os.path.exists(backup_path):
                try:
                    shutil.copy2(exe, backup_path)
                    log_func(">>> Backup créé")
                except Exception as e:
                    log_func(f">>> AVERTISSEMENT: Backup échoué: {e}")
            
            for attempt in range(3):
                try:
                    data[blob_off:blob_off + len(new_blob)] = new_blob
                    struct.pack_into("<Q", data, eidx + 24, len(new_blob))
                    with open(exe, "wb") as f:
                        f.write(data)
                    log_func(">>> SUCCÈS: Fichier patché!")
                    return True
                except PermissionError:
                    log_func(f">>> Permission refusée, nouvel essai... ({attempt + 1}/3)")
                    kill_all_madium_processes()
                    time.sleep(1)
                except Exception as e:
                    log_func(f">>> ERREUR: Écriture impossible: {e}")
                    return False
        
        except Exception as e:
            log_func(f"    ERREUR: {e}")
            continue
    
    log_func(">>> ERREUR: Aucun chemin valide trouvé pour le patch")
    return False

def remove_patch(log_func):
    exe = get_exe_path()
    if not exe or not os.path.exists(exe):
        log_func(">>> ERREUR: Madium.exe introuvable!")
        return False
    
    kill_all_madium_processes()
    log_func(">>> Fermeture des processus...")
    
    backup_path = exe + ".bak"
    if not os.path.exists(backup_path):
        log_func(">>> ERREUR: Aucun backup trouvé!")
        return False
    
    try:
        for attempt in range(3):
            try:
                shutil.copy2(backup_path, exe)
                log_func(">>> SUCCÈS: Original restauré!")
                return True
            except PermissionError:
                log_func(f">>> Permission refusée, nouvel essai... ({attempt + 1}/3)")
                kill_all_madium_processes()
                time.sleep(1)
    except Exception as e:
        log_func(f">>> ERREUR: Restauration impossible: {e}")
    
    return False

def main():
    if not is_admin():
        elevate()
        return
    
    try:
        root = tk.Tk()
        app = MadiumPatcherApp(root)
        root.mainloop()
    except Exception as e:
        try:
            ctypes.windll.user32.MessageBoxW(
                0, f"Erreur: {e}", "Madium Tool Error", 0x10
            )
        except:
            print(f"Error: {e}")
            input("Press Enter to exit...")

if __name__ == "__main__":
    if sys.argv[0].endswith('.py'):
        kernel32 = ctypes.WinDLL('kernel32')
        user32 = ctypes.WinDLL('user32')
        hWnd = kernel32.GetConsoleWindow()
        if hWnd:
            user32.ShowWindow(hWnd, 0)
    
    main()
