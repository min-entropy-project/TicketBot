#!/bin/bash

# ChromeDriver 更新脚本
# 此脚本帮助下载匹配的 ChromeDriver 版本

echo "🔍 检查 Chrome 版本..."
CHROME_VERSION=$(/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | head -1)
CHROME_MAJOR=$(echo $CHROME_VERSION | cut -d. -f1)

if [ -z "$CHROME_VERSION" ]; then
    echo "❌ 无法检测 Chrome 版本"
    exit 1
fi

echo "✅ Chrome 版本: $CHROME_VERSION (主版本: $CHROME_MAJOR)"

# 检测系统架构
ARCH=$(uname -m)
if [ "$ARCH" = "arm64" ]; then
    PLATFORM="mac-arm64"
else
    PLATFORM="mac-x64"
fi

echo "📦 系统架构: $ARCH ($PLATFORM)"

# Chrome for Testing 的下载 URL
BASE_URL="https://edgedl.me.gvt1.com/edgedl/chrome/chrome-for-testing"
DOWNLOAD_URL="${BASE_URL}/${CHROME_VERSION}/${PLATFORM}/chromedriver-${PLATFORM}.zip"

echo ""
echo "📥 下载 ChromeDriver ${CHROME_VERSION}..."
echo "   来源: Chrome for Testing"
echo ""

# 创建临时目录
TMP_DIR=$(mktemp -d)
cd "$TMP_DIR"

# 下载 ChromeDriver
if curl -L -o chromedriver.zip "$DOWNLOAD_URL" 2>/dev/null; then
    echo "✅ 下载成功"
else
    echo "❌ 下载失败"
    echo ""
    echo "💡 请手动下载："
    echo "   1. 访问: https://googlechromelabs.github.io/chrome-for-testing/"
    echo "   2. 找到 Chrome ${CHROME_MAJOR} 版本"
    echo "   3. 下载 ${PLATFORM} 版本的 chromedriver"
    echo "   4. 解压并替换 webdriver/chromedriver"
    rm -rf "$TMP_DIR"
    exit 1
fi

# 解压
unzip -q chromedriver.zip
if [ $? -ne 0 ]; then
    echo "❌ 解压失败"
    rm -rf "$TMP_DIR"
    exit 1
fi

# 查找 chromedriver 文件
CHROMEDRIVER_FILE=$(find . -name "chromedriver" -type f | head -1)
if [ -z "$CHROMEDRIVER_FILE" ]; then
    echo "❌ 找不到 chromedriver 文件"
    rm -rf "$TMP_DIR"
    exit 1
fi

# 复制到项目目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_PATH="${SCRIPT_DIR}/webdriver/chromedriver"

# 备份旧版本
if [ -f "$TARGET_PATH" ]; then
    BACKUP_PATH="${TARGET_PATH}.backup.$(date +%Y%m%d_%H%M%S)"
    cp "$TARGET_PATH" "$BACKUP_PATH"
    echo "✅ 已备份旧版本到: $BACKUP_PATH"
fi

# 复制新版本
cp "$CHROMEDRIVER_FILE" "$TARGET_PATH"
chmod +x "$TARGET_PATH"

# 清理临时文件
rm -rf "$TMP_DIR"

echo ""
echo "✅ ChromeDriver 更新成功！"
echo "   新版本路径: $TARGET_PATH"
echo ""
echo "🔍 验证版本..."
"$TARGET_PATH" --version

