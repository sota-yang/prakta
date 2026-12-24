# 幻灯片和 PDF

`$P` 是 `"${PRAKTA_CLI:-prakta}"`。

## 需要什么

不需要填写，默认启用。Prakta 所在的机器上装有两个程序时，预览和原文件一致：

- LibreOffice（`soffice`）：把 pptx、ppt、odp 转成 PDF。
- poppler（`pdftoppm`）：把 PDF 转成图片。

没有它们时，pptx 只显示文字和位置，PDF、ppt、odp 不能预览。

## 先自己查

```sh
command -v soffice pdftoppm
$P plugin connect slides         # 缺少哪一个会写在结果里
```

## 安装

```sh
brew install --cask libreoffice && brew install poppler                   # macOS
sudo -n apt-get install -y libreoffice-impress poppler-utils              # Debian、Ubuntu
sudo -n dnf install -y libreoffice-impress poppler-utils                  # Fedora、RHEL
sudo -n pacman -S --noconfirm libreoffice-fresh poppler                   # Arch
```

LibreOffice 有几百 MB，在后台安装。`sudo -n` 提示需要密码时，把那条命令发给主人，请他在终端里运行；不要问他要
密码。幻灯片里有中文时，再装中文字体：`fonts-noto-cjk`（Fedora 是 `google-noto-sans-cjk-fonts`，Arch 是
`noto-fonts-cjk`）。

macOS 上 `soffice` 不在 PATH 里时：

```sh
ln -s /Applications/LibreOffice.app/Contents/MacOS/soffice /usr/local/bin/soffice
```

## 怎样算成功

`$P plugin connect slides` 返回成功，没有提到缺少的程序。装好后不用重启，已经打开的文件重新打开一次。

## 常见问题

- 中文显示成方框：没有中文字体，按上面安装。
- 转换失败：多半是文件损坏或加了密码，在这台机器上试 `soffice --headless --convert-to pdf --outdir /tmp <文件>`，
  看它的报错。
- 版式和 PowerPoint 里略有不同：由 LibreOffice 绘制，缺少的字体会被替换，装上文件用的字体。
- 只显示前 100 页：预览的上限，原文件不受影响。
