"""Windows desktop hosts. Match executables, not arbitrary window titles."""
import re

CLIENTS={
    'agy':('AGY','antigravity.exe'),
    'zcode':('ZCode','zcode.exe'),
    'codex':('Codex','codex.exe'),
    'wb':('WorkBuddy','workbuddy.exe workbuddy-app.exe'),
    'opencode':('OpenCode','opencode.exe opencode-desktop.exe opencode_desktop.exe'),
    'cc':('Claude Code',''),
    'claude':('Claude','claude.exe'),
    'cursor':('Cursor','cursor.exe'),
    'windsurf':('Windsurf','windsurf.exe'),
    'trae':('Trae','trae.exe trae-cn.exe traecn.exe trae-solo.exe'),
    'vscode':('VS Code','code.exe code-insiders.exe'),
    'kiro':('Kiro','kiro.exe'),
    'qoder':('Qoder','qoder.exe'),
    'codebuddy':('CodeBuddy','codebuddy.exe codebuddy-cn.exe'),
    'copilot':('Copilot','copilot.exe copilotapp.exe copilotapphost.exe'),
    'chatgpt':('ChatGPT','chatgpt.exe'),
    'gemini':('Gemini','gemini.exe'),
    'zed':('Zed','zed.exe'),
    'warp':('Warp','warp.exe warp-terminal.exe'),
    'doubao':('豆包','doubao.exe'),
    'yuanbao':('腾讯元宝','yuanbao.exe tencentyuanbao.exe'),
    'kimi':('Kimi','kimi.exe'),
    'cherry':('Cherry Studio','cherrystudio.exe'),
    'lingma':('通义灵码','lingma.exe tongyilingma.exe'),
    'jets':('JetBrains AI','idea64.exe pycharm64.exe webstorm64.exe rider64.exe clion64.exe goland64.exe rustrover64.exe datagrip64.exe'),
}
LABELS={k:row[0] for k,row in CLIENTS.items()}
EXE={name:key for key,(_,names) in CLIENTS.items() for name in names.split()}
EXE.update({'code - insiders.exe':'vscode','trae cn.exe':'trae','trae solo.exe':'trae','cherry studio.exe':'cherry'})
TERMINALS={'windowsterminal.exe','openconsole.exe','conhost.exe','wezterm-gui.exe','alacritty.exe','mintty.exe'}
IDE={'cursor','vscode','kiro','windsurf','trae','qoder','codebuddy','zed','jets','lingma','warp','agy','zcode'}
NATIVE={'agy','zcode'}

def identify(name,exe=''):
    name=name.lower()
    if name=='chatgpt.exe' and re.search(r'(?i)(?:codex|openai\.codex)[_-]',exe):
        return 'codex'
    return EXE.get(name)

def terminal_source(title):
    # Limit the match to an explicit CLI name, never the directory in a shell title.
    m=re.match(r'(?i)^[^\w:/\\]{0,5}(claude(?: code)?|codex|opencode|gemini(?: cli)?|copilot(?: cli)?)(?:\s|$|[·|:—-])',title.strip())
    if m:return {'claude':'cc'}.get(m[1].lower().split()[0],m[1].lower().split()[0])

