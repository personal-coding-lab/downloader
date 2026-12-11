import os
import json
import queue
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse
import winreg


def refresh_path():
    for root, key in ((winreg.HKEY_CURRENT_USER, r'Environment'),
                      (winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment')):
        try:
            with winreg.OpenKey(root, key) as k:
                value, _ = winreg.QueryValueEx(k, 'Path')
                os.environ['PATH'] += os.pathsep + os.path.expandvars(value)
        except OSError:
            pass
    os.environ['PATH'] += os.pathsep + os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Microsoft', 'WinGet', 'Links')


refresh_path()
root = tk.Tk()
root.title('YouTube Downloader')
root.geometry('650x550')
root.minsize(540, 430)
frame = ttk.Frame(root, padding=15)
frame.pack(fill='both', expand=True)
ttk.Label(frame, text='YouTube 영상 주소').pack(anchor='w')
url = ttk.Entry(frame)
url.pack(fill='x', pady=(4, 12))
ttk.Label(frame, text='다운로드 형식').pack(anchor='w')
download_format = tk.StringVar(value='MP4')
format_box = ttk.Combobox(frame, textvariable=download_format, values=('MP4', 'MP3'), state='readonly')
format_box.pack(fill='x', pady=(4, 12))
ttk.Label(frame, text='다운로드 화질').pack(anchor='w')
quality_row = ttk.Frame(frame)
quality_row.pack(fill='x', pady=(4, 12))
quality = tk.StringVar(value='최고 화질')
quality_box = ttk.Combobox(quality_row, textvariable=quality, values=('최고 화질',), state='readonly')
quality_box.pack(side='left', fill='x', expand=True)
quality_button = ttk.Button(quality_row, text='화질 목록 조회')
quality_button.pack(side='left', padx=(5, 0))
quality_address = None
quality_lookup_in_progress = False
ttk.Label(frame, text='저장 폴더').pack(anchor='w')
folder_row = ttk.Frame(frame)
folder_row.pack(fill='x', pady=(4, 12))
folder = tk.StringVar(value=os.path.join(os.path.expanduser('~'), 'Downloads'))
ttk.Entry(folder_row, textvariable=folder).pack(side='left', fill='x', expand=True)
ttk.Button(folder_row, text='찾아보기', command=lambda: folder.set(filedialog.askdirectory() or folder.get())).pack(side='left', padx=(5, 0))
output = tk.Text(frame, height=10, wrap='word', state='disabled')
output.pack(fill='both', expand=True, pady=(8, 0))
messages = queue.Queue()


def log(text):
    output.configure(state='normal')
    output.insert('end', text + '\n')
    output.see('end')
    output.configure(state='disabled')


def poll():
    global quality_address, quality_lookup_in_progress
    try:
        while True:
            kind, text = messages.get_nowait()
            if kind == 'qualities':
                address, heights = text
                quality_lookup_in_progress = False
                quality_button.configure(state='normal' if download_format.get() == 'MP4' else 'disabled')
                if address == url.get().strip():
                    quality_address = address
                    quality_box.configure(values=['최고 화질'] + [f'{h}p' for h in heights])
                    quality.set('최고 화질')
                    log('화질 목록을 불러왔습니다.' if heights else '해상도 정보를 찾지 못했습니다. 최고 화질로 다운로드할 수 있습니다.')
                else:
                    log('주소가 변경되어 조회한 화질 목록을 적용하지 않았습니다.')
                continue
            if kind == 'quality_error':
                quality_lookup_in_progress = False
                quality_button.configure(state='normal' if download_format.get() == 'MP4' else 'disabled')
            if kind == 'done':
                button.configure(state='normal')
            log(text)
    except queue.Empty:
        pass
    root.after(150, poll)


def runtime_options(executable):
    # yt-dlp enables Deno by default, but Node.js must be enabled explicitly.
    executable_dir = os.path.dirname(executable)
    if shutil.which('deno') or os.path.isfile(os.path.join(executable_dir, 'deno.exe')):
        return []
    if shutil.which('node') or os.path.isfile(os.path.join(executable_dir, 'node.exe')):
        return ['--js-runtimes', 'node']
    return []


def run_download(address, destination, executable, height, selected_format):
    args = [executable, '--newline', '--no-playlist'] + runtime_options(executable)
    if selected_format == 'MP3':
        args += ['-f', 'bestaudio/best', '--extract-audio', '--audio-format', 'mp3']
    else:
        limit = f'[height<={height}]' if height else ''
        selector = f'bv{limit}+ba/b{limit}'
        args += ['-f', selector, '-S', 'res', '--merge-output-format', 'mp4', '--remux-video', 'mp4']
    args += ['-P', destination, '--', address]
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding='utf-8', errors='replace',
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for line in proc.stdout:
            messages.put(('log', line.rstrip()))
        code = proc.wait()
        messages.put(('done', '다운로드 완료' if code == 0 else f'다운로드 실패 (종료 코드 {code}). 위 로그를 확인하세요.'))
    except Exception as exc:
        messages.put(('done', f'실행 실패: {exc}'))


def valid_address(address):
    parsed = urlparse(address)
    host = (parsed.hostname or '').lower()
    if parsed.scheme not in ('http', 'https') or not (host in ('youtube.com', 'youtu.be') or host.endswith('.youtube.com')):
        messagebox.showerror('주소 오류', '올바른 YouTube 영상 주소를 입력하세요.')
        return False
    return True


def fetch_qualities(address, executable):
    try:
        args = [executable, '--dump-single-json', '--no-playlist'] + runtime_options(executable) + ['--', address]
        result = subprocess.run(args,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding='utf-8', errors='replace',
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            messages.put(('quality_error', f'화질 조회 실패: {result.stderr.strip()}'))
            return
        if result.stderr.strip():
            messages.put(('log', result.stderr.strip()))
        info = json.loads(result.stdout)
        heights = sorted({f['height'] for f in info.get('formats', [])
                          if f.get('vcodec') not in (None, 'none')
                          and isinstance(f.get('height'), int) and f['height'] > 0}, reverse=True)
        messages.put(('qualities', (address, heights)))
    except Exception as exc:
        messages.put(('quality_error', f'화질 조회 실패: {exc}'))


def lookup_qualities():
    global quality_lookup_in_progress
    address = url.get().strip()
    if not valid_address(address):
        return
    executable = shutil.which('yt-dlp')
    if not executable:
        messagebox.showerror('설치 필요', 'yt-dlp를 찾을 수 없습니다. 설치 후 프로그램을 다시 실행하세요.')
        return
    quality_lookup_in_progress = True
    quality_button.configure(state='disabled')
    log('영상의 화질 목록을 조회합니다...')
    threading.Thread(target=fetch_qualities, args=(address, executable), daemon=True).start()


quality_button.configure(command=lookup_qualities)


def update_format(event=None):
    is_video = download_format.get() == 'MP4'
    quality_box.configure(state='readonly' if is_video else 'disabled')
    quality_button.configure(state='normal' if is_video and not quality_lookup_in_progress else 'disabled')
    button.configure(text=f'{download_format.get()} 다운로드')


def start():
    address = url.get().strip()
    if not valid_address(address):
        return
    executable = shutil.which('yt-dlp')
    if not executable:
        messagebox.showerror('설치 필요', 'yt-dlp를 찾을 수 없습니다. 설치 후 프로그램을 다시 실행하세요.')
        return
    if not os.path.isdir(folder.get()):
        messagebox.showerror('폴더 오류', '존재하는 저장 폴더를 선택하세요.')
        return
    selected_format = download_format.get()
    if not shutil.which('ffmpeg'):
        messagebox.showerror('설치 필요', '고화질 영상 합치기와 MP3 변환에 필요한 ffmpeg를 찾을 수 없습니다. 설치 후 프로그램을 다시 실행하세요.')
        return
    executable_dir = os.path.dirname(executable)
    if not any(shutil.which(name) or os.path.isfile(os.path.join(executable_dir, name + '.exe'))
               for name in ('deno', 'node')):
        log('경고: Deno 또는 Node.js를 찾을 수 없습니다. 일부 YouTube 화질이 표시되지 않을 수 있습니다.')
    if selected_format == 'MP4' and quality.get() != '최고 화질' and quality_address != address:
        messagebox.showerror('화질 확인', '주소가 변경되었습니다. 화질 목록을 다시 조회하거나 최고 화질을 선택하세요.')
        return
    height = int(quality.get()[:-1]) if selected_format == 'MP4' and quality.get() != '최고 화질' else None
    button.configure(state='disabled')
    log('다운로드를 시작합니다...')
    threading.Thread(target=run_download, args=(address, folder.get(), executable, height, selected_format), daemon=True).start()


button = ttk.Button(frame, text='MP4 다운로드', command=start)
button.pack(anchor='w')
format_box.bind('<<ComboboxSelected>>', update_format)
ttk.Label(frame, text='다운로드 및 사용 권한과 YouTube 이용약관을 확인하세요.').pack(anchor='w', pady=(8, 0))
root.after(150, poll)
root.mainloop()
