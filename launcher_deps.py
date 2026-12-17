"""仅用于 PyInstaller 收集启动器依赖，避免 app.pyz 更新后缺库。"""
# noqa: F401
# 第三方依赖
import requests
import urllib3
import certifi
import PIL
import PIL.Image
import PIL.ImageTk
import cryptography
from cryptography.hazmat.primitives.ciphers import Cipher
import tkinter
import tkinter.colorchooser
import tkinter.filedialog
import tkinter.messagebox
import tkinter.ttk
import pystray
import win11toast

# app.pyz 会用到的标准库（PyInstaller 不分析 pyz，需要显式收集）
import base64
import ctypes
import ctypes.wintypes
import dataclasses
import datetime
import email
import email.header
import email.mime
import email.mime.multipart
import email.mime.text
import email.utils
import hashlib
import html
import io
import json
import logging
import logging.handlers
import pathlib
import queue
import re
import shutil
import smtplib
import ssl
import subprocess
import tempfile
import threading
import time
import typing
import urllib.parse
import winreg
import zipimport
import truststore
