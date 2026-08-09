---
layout: home

hero:
  name: "Nguyên Books"
  text: "Tủ Sách Điện Tử & Ghi Chú"
  tagline: "Tổng hợp các bộ sách kinh điển, triết học và bài giảng khoa học"
  actions:
    - theme: brand
      text: Plato - Cộng Hòa
      link: /plato/vi/
    - theme: alt
      text: Jill Brain
      link: /jill-brain/vi/

features:
  - title: 🏛️ Plato - Cộng Hòa (Politeia)
    details: Tác phẩm triết học kinh điển của Plato bàn về thể chế, nhà nước và công lý.
    link: /plato/vi/
  - title: 🧠 Jill Bolte Taylor - Whole Brain Living
    details: Sống với trọn bộ não - Khám phá 4 tính cách trong bộ não con người.
    link: /jill-brain/vi/
  - title: ⚡ Jill Bolte Taylor - My Stroke of Insight
    details: Trải nghiệm thức tỉnh của một nhà khoa học giúp hiểu sâu hơn về bộ não.
    link: /jill-stroke/vi/
  - title: ⚛️ Feynman Lectures on Physics (Tiếng Việt)
    details: Bài giảng Vật lý nổi tiếng của Richard Feynman (bản dịch tiếng Việt).
    link: /feyman-vi/v1-1/1
  - title: 📚 Feynman Lectures on Physics (English)
    details: Bài giảng Vật lý của Richard Feynman (bản tiếng Anh gốc).
    link: /feyman/v1/1
---

## 📚 Danh Sách Các Bộ Sách

- [🏛️ **Plato - Cộng Hòa (Politeia)**](/plato/vi/)
- [🧠 **Jill Bolte Taylor - Whole Brain Living**](/jill-brain/vi/)
- [⚡ **Jill Bolte Taylor - My Stroke of Insight**](/jill-stroke/vi/)
- [⚛️ **Feynman Lectures on Physics (Bản Tiếng Việt)**](/feyman-vi/v1-1/1)
- [📚 **Feynman Lectures on Physics (Bản Tiếng Anh)**](/feyman/v1/1)

---

## 🛠 Hướng Dẫn Tạo `nav.json` Bằng CLI `gennav`

Sử dụng CLI `gennav` từ package `vitepress-next-prev-nav` để tự động quét các file `.md` trong thư mục sách và tạo file `nav.json` điều hướng (Bài trước / Bài sau):

### 1. Chạy lệnh tạo `nav.json`

```bash
# Quét thư mục sách và tự động tạo file nav.json trong thư mục đó:
npx gennav plato/vi/
npx gennav jill-brain/vi/
npx gennav jill-stroke/vi/
npx gennav feyman-vi/v1-1/
npx gennav feyman/v1/
```

### 2. Khai báo `nav.json` vào `.vitepress/config.mts`

Import các file `nav.json` đã tạo và truyền vào plugin `FilelistNav`:

```ts
import { defineConfig, FilelistNav } from 'vitepress-next-prev-nav'
import platoNav from '../plato/vi/meta/nav.json'
import jillBrainNav from '../jill-brain/vi/meta/nav.json'
import feymanViNav from '../feyman-vi/v1-1/nav.json'
import feymanNav from '../feyman/v1/nav.json'

export default defineConfig({
  title: "Nguyên Books",
  plugins: [
    FilelistNav(platoNav, jillBrainNav, feymanViNav, feymanNav)
  ]
})
```


