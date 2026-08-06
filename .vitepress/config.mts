//import { defineConfig } from 'vitepress'
import { defineConfig, FilelistNav } from 'vitepress-next-prev-nav'
import feymanNav from '../feyman/v1/nav.json'

// https://vitepress.dev/reference/site-config
export default defineConfig({
  title: "Nguyên Books",
  description: "A VitePress Site",
  plugins: [
      FilelistNav(feymanNav),
  ],
  themeConfig: {
    // https://vitepress.dev/reference/default-theme-config
    nav: [
      { text: 'Home', link: '/' },
      { text: 'Examples', link: '/markdown-examples' }
    ],


    socialLinks: [
      { icon: 'github', link: 'https://github.com/vuejs/vitepress' }
    ]
  }
})
