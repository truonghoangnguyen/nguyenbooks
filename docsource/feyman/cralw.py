import email
import os
import re
from bs4 import BeautifulSoup
from markdownify import markdownify as md

def convert_mhtml_to_md(mhtml_path, output_md_path, image_dir="images"):
    # 1. Tạo thư mục lưu hình ảnh nếu chưa có
    os.makedirs(image_dir, exist_ok=True)

    # 2. Đọc file MHTML (MHTML có cấu trúc giống file email eml)
    with open(mhtml_path, 'r', encoding='utf-8', errors='ignore') as f:
        msg = email.message_from_file(f)

    html_content = ""
    image_mapping = {}

    # 3. Lặp qua các thành phần của file MHTML
    for part in msg.walk():
        content_type = part.get_content_type()
        content_id = part.get("Content-ID", "")
        content_location = part.get("Content-Location", "")

        # Lấy nội dung HTML
        if content_type == "text/html":
            html_content = part.get_payload(decode=True).decode('utf-8', errors='ignore')
        
        # Trích xuất và lưu hình ảnh
        elif content_type.startswith("image/"):
            filename = part.get_filename()
            
            # Xử lý nếu không có sẵn tên file
            if not filename:
                if content_location:
                    filename = os.path.basename(content_location)
                elif content_id:
                    filename = content_id.strip("<>") + "." + content_type.split("/")[-1]
                else:
                    import uuid
                    filename = f"img_{uuid.uuid4().hex[:8]}.{content_type.split('/')[-1]}"

            # Xóa các ký tự đặc biệt trong tên file để tránh lỗi hệ điều hành
            filename = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', filename)
            img_path = os.path.join(image_dir, filename)

            # Ghi file hình ảnh
            with open(img_path, 'wb') as img_f:
                img_f.write(part.get_payload(decode=True))

            # Lưu lại mapping để thay thế đường dẫn trong HTML
            if content_id:
                image_mapping[f"cid:{content_id.strip('<>')}"] = img_path
            if content_location:
                image_mapping[content_location] = img_path

    # 4. Cập nhật lại đường dẫn ảnh trong HTML bằng BeautifulSoup
    soup = BeautifulSoup(html_content, 'html.parser')
    for img in soup.find_all('img'):
        src = img.get('src')
        if src in image_mapping:
            img['src'] = image_mapping[src]
        else:
            # Xử lý các đường dẫn tương đối
            for key, val in image_mapping.items():
                if src and src.endswith(key.split('/')[-1]):
                    img['src'] = val
                    break

    # 5. Chuyển đổi HTML đã xử lý sang định dạng Markdown
    md_content = md(str(soup), heading_style="ATX")

    # 6. Lưu ra file .md
    with open(output_md_path, 'w', encoding='utf-8') as f:
        f.write(md_content)

    print(f"✅ Đã chuyển đổi thành công!")
    print(f"📄 File Markdown: {output_md_path}")
    print(f"🖼️ Hình ảnh được lưu tại: {image_dir}/")

# --- CÁCH SỬ DỤNG ---
if __name__ == "__main__":
    # Thay đổi đường dẫn tới file MHTML của bạn tại đây
    input_file = "./src/1.mhtml"
    output_file = "1.md"
    
    convert_mhtml_to_md(input_file, output_file)