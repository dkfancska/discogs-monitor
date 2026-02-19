// Кэш загруженных изображений по discogs_id
const _carouselCache = {};

function carouselNav(el, dir) {
    const discogsId = el.dataset.discogsId;
    if (!discogsId) return;

    // Ленивая подгрузка при первом клике
    if (!_carouselCache[discogsId]) {
        _carouselCache[discogsId] = 'loading';
        fetch(`/api/release/${discogsId}/images`)
            .then(r => r.json())
            .then(images => {
                if (images.length > 1) {
                    _carouselCache[discogsId] = images;
                    _buildSlides(el, images);
                    _showSlide(el, dir === 1 ? 1 : images.length - 1);
                } else {
                    _carouselCache[discogsId] = 'single';
                    // Скрываем стрелки — только 1 изображение
                    el.querySelectorAll('.carousel-btn').forEach(b => b.style.display = 'none');
                }
            })
            .catch(() => { _carouselCache[discogsId] = 'error'; });
        return;
    }
    if (_carouselCache[discogsId] === 'loading' || _carouselCache[discogsId] === 'single' || _carouselCache[discogsId] === 'error') return;

    const slides = el.querySelectorAll('.carousel-slide');
    let cur = 0;
    slides.forEach((s, i) => { if (s.classList.contains('active')) cur = i; });
    let next = (cur + dir + slides.length) % slides.length;
    _showSlide(el, next);
}

function _buildSlides(el, images) {
    // Удаляем старые слайды кроме первого
    const existing = el.querySelectorAll('.carousel-slide');
    const first = existing[0];
    const alt = first.tagName === 'IMG' ? first.alt : '';

    // Очищаем все слайды и строим заново
    existing.forEach(s => s.remove());

    images.forEach((img, i) => {
        const slide = document.createElement('img');
        slide.src = img.image_url;
        slide.alt = alt;
        slide.className = 'carousel-slide w-full h-full object-cover absolute inset-0 transition-opacity duration-300';
        if (i === 0) slide.classList.add('active');
        else slide.style.opacity = '0';
        el.insertBefore(slide, el.querySelector('.carousel-btn'));
    });

    _buildDots(el, images.length);
}

function _showSlide(el, idx) {
    const slides = el.querySelectorAll('.carousel-slide');
    slides.forEach((s, i) => {
        if (i === idx) {
            s.classList.add('active');
            s.style.opacity = '1';
        } else {
            s.classList.remove('active');
            s.style.opacity = '0';
        }
    });
    // Обновляем точки
    const dots = el.querySelectorAll('.carousel-dot');
    dots.forEach((d, i) => {
        d.classList.toggle('bg-white', i === idx);
        d.classList.toggle('bg-white/40', i !== idx);
    });
}

function _buildDots(el, count) {
    const container = el.querySelector('.carousel-dots');
    if (!container || count <= 1) return;
    container.innerHTML = '';
    for (let i = 0; i < count; i++) {
        const dot = document.createElement('button');
        dot.className = `carousel-dot w-2 h-2 rounded-full transition-colors ${i === 0 ? 'bg-white' : 'bg-white/40'}`;
        dot.onclick = (e) => { e.stopPropagation(); _showSlide(el, i); };
        container.appendChild(dot);
    }
}
