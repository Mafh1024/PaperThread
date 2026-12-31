<!-- Inspira UI · Book 的封面、书脊和书页。改为轻量期刊插图，不依赖 Tailwind。
     https://github.com/unovue/inspira-ui/tree/main/app/components/inspira/ui/book
     MIT 版权声明见 public/InspiraUI-LICENSE.txt。 -->
<template>
  <div class="books" aria-hidden="true">
    <div v-for="i in 3" :key="i" class="volume">
      <div class="back-cover"></div>
      <div class="pages"></div>
      <div class="cover">
        <svg viewBox="0 0 124 158" fill="none">
          <path v-for="n in 24" :key="n" :d="`M -16 ${103+n*2} C 52 ${118-n*4}, 65 ${10+n*7}, 156 ${-4+n*3}`" stroke="currentColor" stroke-width=".75"/>
          <path d="M23 21h63 M23 26h39 M23 139h16" stroke="currentColor" stroke-width="2"/>
        </svg>
      </div>
    </div>
  </div>
</template>
<style scoped>
.books { position:absolute; width:290px; height:170px; perspective:800px; pointer-events:none }
.volume {
  position:absolute; top:5px; width:124px; height:158px; transform-style:preserve-3d;
  transform:rotateX(17deg) rotateZ(18deg) rotateY(-24deg);
  right:12px; --from:#b0b9ed; --to:#fff; color:#9399df;
}
.volume:nth-child(2) { right:70px; top:0; transform:rotateX(13deg) rotateZ(3deg) rotateY(-24deg); --from:#7770d8; --to:#d6cbff; color:#f6f4ff }
.volume:nth-child(3) { right:122px; top:16px; transform:rotateX(13deg) rotateZ(-13deg) rotateY(-24deg); --from:#223dbd; --to:#709bff; color:#dae9ff }
.cover,.back-cover { position:absolute; inset:0; overflow:hidden; border-radius:3px 8px 8px 3px; background:linear-gradient(35deg,var(--from),var(--to)) }
.cover { transform:translateZ(6px); border-top:1px solid #ffffff90 }
.cover:before {
  content:""; position:absolute; top:0; left:0; height:100%; width:8.2%;
  background:linear-gradient(90deg,transparent 12%,#ffffff40 29.25%,transparent 50.5% 75.25%,#ffffff40 91%,transparent),
    linear-gradient(90deg,#00000008,#0000001a 12%,transparent 30%,#00000005 50%,#0003 73.5%,#0008 75.25%,#00000026 85.25%,transparent);
  opacity:.52
}
.back-cover { transform:translateZ(-6px); box-shadow:9px 14px 18px #2734613b }
.pages { position:absolute; inset:3px auto 3px 0; width:11px; transform:translateX(116px) rotateY(90deg); background:repeating-linear-gradient(90deg,#e0e5fa,#fff 2px) }
</style>
