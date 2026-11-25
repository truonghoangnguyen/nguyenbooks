//import { defineConfig } from 'vitepress'
import { defineConfig, FilelistNav } from 'vitepress-next-prev-nav'
import feymanNav from '../feyman/v1/nav.json'
import feymanViNav from '../feyman-vi/v1-1/nav.json'
import jillBrain from '../jill-brain/vi/meta/nav.json'
import jillStroke from '../jill-stroke/vi/meta/nav.json'
import attension from '../attention/meta/nav.json'
import { katex } from '@mdit/plugin-katex'

const mathMLElements = [
  'math', 'maction', 'maligngroup', 'malignmark', 'menclose', 'merror', 'mfenced',
  'mfrac', 'mi', 'mlongdiv', 'mmultiscripts', 'mn', 'mo', 'mover', 'mpadded',
  'mphantom', 'mroot', 'mrow', 'ms', 'mscarries', 'mscarry', 'msgroup', 'msline',
  'mspace', 'msqrt', 'msrow', 'mstack', 'mstyle', 'msub', 'msup', 'msubsup',
  'mtable', 'mtd', 'mtext', 'mtr', 'munder', 'munderover', 'semantics', 'annotation',
  'annotation-xml'
]

export default defineConfig({
  title: "Nguyên Books",
  description: "A VitePress Site",
  srcExclude: [
    '**/docsource/**',
    '**/feyman/**'
  ],
  ignoreDeadLinks: true,
  plugins: [
      FilelistNav(feymanNav, feymanViNav, jillBrain, jillStroke, attension),
  ],
  head: [
    ['link', {
      rel: 'stylesheet',
      href: 'https://fonts.googleapis.com/css2?family=Noto+Serif:ital,wght@0,400;0,600;0,700;1,400&display=swap',
    }],
    ['link', { rel: 'stylesheet', href: 'https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.8/katex.min.css' }]
  ],
 markdown: {
    config: (md) => {
       //md.use(katex) // Sử dụng plugin
       md.use(katex, { output: 'html' })
    }
  }
})
