import sys
import xbmcgui
import xbmcplugin

handle = int(sys.argv[1])
item = xbmcgui.ListItem(label="Hello from Nick's repo - v1.0.0")
xbmcplugin.addDirectoryItem(handle, "", item, isFolder=False)
xbmcplugin.endOfDirectory(handle)
