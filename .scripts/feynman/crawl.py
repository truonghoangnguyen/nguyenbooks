import asyncio
import os
import re
import gzip
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from markdownify import markdownify as md
from playwright.async_api import async_playwright
from playwright_stealth import Stealth


async def crawl_feynman_to_md(url: str, output_md: str = None, images_dir: str = "images"):
    os.makedirs(images_dir, exist_ok=True)

    if output_md is None:
        slug = urlparse(url).path.strip("/").replace("/", "_") or "index"
        output_md = f"{slug}.md"

    async with Stealth().use_async(async_playwright()) as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-setuid-sandbox",
            ],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
        )
        page = await context.new_page()

        print(f"🌐 Đang mở: {url}")
        await page.goto(url, wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(5000)
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(2000)

        html = await page.content()
        await browser.close()

    # ---- Phân tích HTML ----
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
        tag.decompose()

    # ---- Thu thập URL hình ảnh ----
    print("🖼️  Đang thu thập URL hình ảnh...")
    img_urls = {}  # {absolute_url: local_filename}

    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src")
        if not src or src.startswith("data:"):
            continue
        absolute_url = urljoin(url, src)
        if absolute_url in img_urls:
            continue

        parsed = urlparse(absolute_url)
        filename = os.path.basename(parsed.path) or "image"
        if "." not in filename:
            filename += ".png"

        # Nếu là file .svgz, giữ nguyên tên nhưng sẽ xử lý giải nén sau
        base, ext = os.path.splitext(filename)
        counter = 1
        final_name = filename
        while final_name in img_urls.values():
            final_name = f"{base}_{counter}{ext}"
            counter += 1

        img_urls[absolute_url] = final_name

    # ---- Tải hình ảnh với ghi log chi tiết ----
    print(f"\n📥 Tìm thấy {len(img_urls)} hình ảnh. Bắt đầu tải...\n")
    print("=" * 80)

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=30,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": url,                     # Rất quan trọng: giả mạo nguồn gốc
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Sec-Fetch-Dest": "image",
            "Sec-Fetch-Mode": "no-cors",
            "Sec-Fetch-Site": "same-origin",
        },
    ) as client:
        for idx, (img_url, local_name) in enumerate(img_urls.items(), 1):
            print(f"\n[{idx}/{len(img_urls)}] 🔗 {img_url}")

            try:
                resp = await client.get(img_url)

                # ---- Ghi log chi tiết ----
                print(f"   ├─ Status      : {resp.status_code}")
                print(f"   ├─ Content-Type: {resp.headers.get('content-type', 'N/A')}")
                print(f"   ├─ Content-Length: {resp.headers.get('content-length', 'N/A')}")
                print(f"   ├─ Server      : {resp.headers.get('server', 'N/A')}")
                print(f"   ├─ Final URL   : {resp.url}")

                if resp.status_code == 403:
                    print(f"   ⚠️  BỊ CHẶN (403 Forbidden)!")
                    print(f"   ├─ Response headers:")
                    for k, v in resp.headers.items():
                        print(f"   │    {k}: {v}")
                    print(f"   └─ Body (500 ký tự đầu):")
                    print(f"        {resp.text[:500]}")

                    # Thử lại với User-Agent khác
                    print(f"   🔄 Thử lại với User-Agent khác...")
                    retry_headers = {
                        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
                        "Referer": url,
                    }
                    resp2 = await client.get(img_url, headers=retry_headers)
                    print(f"   └─ Kết quả thử lại: {resp2.status_code}")
                    if resp2.status_code == 200:
                        resp = resp2

                if resp.status_code == 200:
                    # ---- Xử lý file .svgz (gzip-compressed SVG) ----
                    if img_url.endswith(".svgz") or resp.headers.get("content-type", "").startswith("image/svg"):
                        try:
                            # Thử giải nén nếu là gzip
                            content = resp.content
                            if img_url.endswith(".svgz"):
                                try:
                                    content = gzip.decompress(content)
                                    print(f"   ├─ 🔓 Đã giải nén GZIP thành công")
                                    # Lưu dưới dạng .svg thay vì .svgz
                                    local_name = local_name.replace(".svgz", ".svg")
                                except gzip.BadGzipFile:
                                    print(f"   ├─ ℹ️  Không phải GZIP, lưu nguyên bản")
                            filepath = os.path.join(images_dir, local_name)
                            with open(filepath, "wb") as f:
                                f.write(content)
                            print(f"   └─ ✅ Đã lưu: {local_name} ({len(content):,} bytes)")
                        except Exception as e:
                            print(f"   └─ ❌ Lỗi xử lý SVG: {e}")
                    else:
                        filepath = os.path.join(images_dir, local_name)
                        with open(filepath, "wb") as f:
                            f.write(resp.content)
                        print(f"   └─ ✅ Đã lưu: {local_name} ({len(resp.content):,} bytes)")
                else:
                    print(f"   └─ ❌ Bỏ qua (HTTP {resp.status_code})")

            except Exception as e:
                print(f"   └─ ❌ Lỗi: {type(e).__name__}: {e}")

    print("\n" + "=" * 80)

    # ---- Cập nhật đường dẫn ảnh trong HTML ----
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src")
        if not src or src.startswith("data:"):
            continue
        absolute_url = urljoin(url, src)
        if absolute_url in img_urls:
            local = img_urls[absolute_url].replace(".svgz", ".svg")
            img["src"] = f"{images_dir}/{local}"
            for attr in ["data-src", "data-original", "data-lazy-src", "srcset"]:
                if img.has_attr(attr):
                    del img[attr]

    # ---- Chuyển sang Markdown ----
    print("📝 Đang chuyển đổi sang Markdown...")
    body = soup.find("body") or soup
    markdown_content = md(str(body), heading_style="ATX", bullets="-", strip=["script", "style"])
    markdown_content = re.sub(r"\n{3,}", "\n\n", markdown_content)

    title_tag = soup.find("title")
    if title_tag and not markdown_content.startswith("#"):
        markdown_content = f"# {title_tag.get_text(strip=True)}\n\n{markdown_content}"

    with open(output_md, "w", encoding="utf-8") as f:
        f.write(markdown_content)

    print(f"\n✅ Hoàn tất!")
    print(f"   📄 Markdown: {output_md}")
    print(f"   🖼️  Hình ảnh: {len(img_urls)} file trong '{images_dir}/'")


if __name__ == "__main__":
    asyncio.run(
        crawl_feynman_to_md(
            url="https://www.feynmanlectures.caltech.edu/I_01.html",
            output_md="feynman_I_01.md",
            images_dir="images",
        )
    )