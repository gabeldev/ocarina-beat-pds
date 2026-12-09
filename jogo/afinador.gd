extends Panel
## Afinador e traçado da altura: mostra o sinal que o PDS está medindo, quadro a quadro.
## Recebe os eventos "nivel" do serviço (~20 por segundo: altura estimada pela YIN em MIDI
## fracionário e nível em dBFS). Em cima, a nota mais próxima, a frequência e um ponteiro de
## cents (±50); embaixo, a altura nos últimos segundos, com a nota esperada no modo Aprender.

const TAMANHO := Vector2(280, 376)
const JANELA_S := 4.0  # quanto tempo o traçado mostra
const FAIXA_ST := 3.5  # semitons acima e abaixo do centro do traçado
const AFINADO_CENTS := 10.0
const TOLERANCIA_CENTS := 70.0  # a mesma do jogo para aceitar a nota
const NOMES := ["DÓ", "DÓ♯", "RÉ", "RÉ♯", "MI", "FÁ", "FÁ♯", "SOL", "SOL♯", "LÁ", "LÁ♯", "SI"]
const TINTA := Color("1B2433")
const AMBAR := Color("E9A93A")
const CREME := Color("F3E9D8")
const VERDE := Color("8DE0A0")
const VERMELHO := Color("E07A5F")
const CENTRO_ARCO := Vector2(140, 196)
const RAIO_ARCO := 78.0
const ANG_MIN := deg_to_rad(-155.0)
const ANG_MAX := deg_to_rad(-25.0)
const TRACADO := Rect2(44, 240, 222, 118)

var _historico: Array = []  # [segundos, midi (NAN = sem tom), dbfs, nota esperada, nota recém-aceita]
var _midi := NAN  # última altura com tom
var _ponteiro := 0.0  # cents suavizados
var _presenca := 0.0  # 0 = silêncio, 1 = tom presente (para esmaecer)
var _centro := 81.0  # nota no meio do traçado (suavizada)
var _esperada := -1
var _aceita := -1  # a nota que acabou de ser aceita: continua certa enquanto o jogador a sustenta
var oitava_livre := false  # só a classe da nota importa (assobio, outros instrumentos)
var facil := false  # fácil: a canção vale em qualquer tom, então não há nota esperada absoluta para marcar


func _ready() -> void:
	custom_minimum_size = TAMANHO
	mouse_filter = Control.MOUSE_FILTER_IGNORE


## midi: altura do quadro (null = sem tom); dbfs: nível do quadro.
func amostra(midi, dbfs: float) -> void:
	var m := NAN if midi == null else float(midi)
	_historico.append([_agora(), m, dbfs, -1 if facil else _esperada, -1 if facil else _aceita])
	if not is_nan(m):
		_midi = m


## Nota esperada no modo Aprender (MIDI), ou -1 fora dele; `aceita` é a nota anterior, já aceita.
func definir_esperada(midi: int, aceita := -1) -> void:
	_esperada = midi
	_aceita = aceita


func limpar() -> void:
	_historico.clear()
	_midi = NAN


func _agora() -> float:
	return Time.get_ticks_msec() / 1000.0


func _process(dt: float) -> void:
	var t := _agora()
	while not _historico.is_empty() and t - _historico[0][0] > JANELA_S:
		_historico.pop_front()
	var ultimo_tom: bool = not _historico.is_empty() and not is_nan(_historico[-1][1]) and t - _historico[-1][0] < 0.25
	_presenca = lerpf(_presenca, 1.0 if ultimo_tom else 0.0, 1.0 - exp(-dt * 10.0))
	if not is_nan(_midi):
		_ponteiro = lerpf(_ponteiro, (_midi - roundf(_midi)) * 100.0, 1.0 - exp(-dt * 14.0))
	var alvo_centro := float(_perto(_esperada)) if _esperada >= 0 and not facil else (_midi if not is_nan(_midi) else _centro)
	_centro = lerpf(_centro, alvo_centro, 1.0 - exp(-dt * 4.0))
	queue_redraw()


func _draw() -> void:
	var fonte := ThemeDB.fallback_font
	var serif := get_theme_font("font")
	draw_string(fonte, Vector2(0, 24), "Afinador", HORIZONTAL_ALIGNMENT_CENTER, TAMANHO.x, 15, CREME)

	# nota, oitava e frequência
	var cor_nota := Color(CREME, 0.35 + 0.65 * _presenca)
	if is_nan(_midi) or _presenca < 0.05:
		draw_string(serif, Vector2(0, 70), "—", HORIZONTAL_ALIGNMENT_CENTER, TAMANHO.x, 36, Color(CREME, 0.5))
	else:
		var k := int(roundf(_midi))
		var nome: String = NOMES[posmod(k, 12)]
		var oitava := str(floori(k / 12.0) - 1)
		var w := serif.get_string_size(nome, HORIZONTAL_ALIGNMENT_LEFT, -1, 36).x
		var x := (TAMANHO.x - w - 16) * 0.5
		draw_string(serif, Vector2(x, 70), nome, HORIZONTAL_ALIGNMENT_LEFT, -1, 36, cor_nota)
		draw_string(serif, Vector2(x + w + 3, 56), oitava, HORIZONTAL_ALIGNMENT_LEFT, -1, 18, Color(AMBAR, cor_nota.a))
		var hz := 440.0 * pow(2.0, (_midi - 69.0) / 12.0)
		draw_string(fonte, Vector2(0, 92), "%.1f Hz" % hz, HORIZONTAL_ALIGNMENT_CENTER, TAMANHO.x, 14, Color(CREME, 0.8 * cor_nota.a))

	_desenhar_arco()
	_desenhar_tracado(fonte)


func _angulo(cents: float) -> float:
	return lerpf(ANG_MIN, ANG_MAX, (clampf(cents, -50, 50) + 50.0) / 100.0)


func _desenhar_arco() -> void:
	draw_arc(CENTRO_ARCO, RAIO_ARCO, ANG_MIN, ANG_MAX, 48, Color(CREME, 0.25), 6, true)
	draw_arc(CENTRO_ARCO, RAIO_ARCO, _angulo(-AFINADO_CENTS), _angulo(AFINADO_CENTS), 12, Color(VERDE, 0.85), 6, true)
	for c in [-50, -25, 0, 25, 50]:
		var a := _angulo(c)
		var d := Vector2.from_angle(a)
		draw_line(CENTRO_ARCO + d * (RAIO_ARCO + 6), CENTRO_ARCO + d * (RAIO_ARCO + (14 if c == 0 else 10)), Color(CREME, 0.6), 1.5, true)
	draw_string(ThemeDB.fallback_font, CENTRO_ARCO + Vector2(-RAIO_ARCO - 12, 22), "baixo", HORIZONTAL_ALIGNMENT_LEFT, -1, 12, Color(CREME, 0.6))
	draw_string(ThemeDB.fallback_font, CENTRO_ARCO + Vector2(RAIO_ARCO - 24, 22), "alto", HORIZONTAL_ALIGNMENT_LEFT, -1, 12, Color(CREME, 0.6))
	if is_nan(_midi):
		return
	var afinado := absf(_ponteiro) <= AFINADO_CENTS
	var cor := (VERDE if afinado else AMBAR)
	cor.a = 0.25 + 0.75 * _presenca
	var ponta := CENTRO_ARCO + Vector2.from_angle(_angulo(_ponteiro)) * (RAIO_ARCO - 4)
	draw_line(CENTRO_ARCO, ponta, cor, 3, true)
	draw_circle(CENTRO_ARCO, 6, cor, true, -1, true)
	var txt := "afinado" if afinado else ("%+.0f cents" % _ponteiro)
	draw_string(ThemeDB.fallback_font, CENTRO_ARCO + Vector2(-60, 24), txt, HORIZONTAL_ALIGNMENT_CENTER, 120, 14, cor)


## Sem oitava, a nota esperada é desenhada na oitava mais próxima do que está soando.
func _perto(midi: int) -> int:
	if not oitava_livre or midi < 0 or is_nan(_midi):
		return midi
	return midi + 12 * roundi((_midi - midi) / 12.0)


## Distância em semitons; sem oitava, até a mesma nota na oitava mais próxima.
func _dist(m: float, alvo: int) -> float:
	var d := m - alvo
	if oitava_livre:
		d -= 12.0 * roundf(d / 12.0)
	return absf(d)


func _y(midi: float) -> float:
	var r := TRACADO
	return r.position.y + r.size.y * 0.5 - (midi - _centro) / FAIXA_ST * r.size.y * 0.5


func _desenhar_tracado(fonte: Font) -> void:
	var r := TRACADO
	draw_rect(r, Color(TINTA, 0.55), true)
	# grade: uma linha por semitom, rotulando as notas naturais
	for k in range(int(floorf(_centro - FAIXA_ST)), int(ceilf(_centro + FAIXA_ST)) + 1):
		var y := _y(k)
		if y < r.position.y or y > r.end.y:
			continue
		var nome: String = NOMES[posmod(k, 12)]
		var natural := not nome.contains("♯")
		draw_line(Vector2(r.position.x, y), Vector2(r.end.x, y), Color(CREME, 0.16 if natural else 0.07), 1)
		if natural:
			draw_string(fonte, Vector2(r.position.x - 40, y + 4), nome, HORIZONTAL_ALIGNMENT_RIGHT, 34, 10, Color(CREME, 0.7))
	# nota esperada (Aprender) com a faixa de tolerância do jogo
	if _esperada >= 0 and not facil:
		var esperada := _perto(_esperada)
		var y0 := clampf(_y(esperada + TOLERANCIA_CENTS / 100.0), r.position.y, r.end.y)
		var y1 := clampf(_y(esperada - TOLERANCIA_CENTS / 100.0), r.position.y, r.end.y)
		draw_rect(Rect2(r.position.x, y0, r.size.x, y1 - y0), Color(AMBAR, 0.14), true)
		var ye := _y(esperada)
		if ye >= r.position.y and ye <= r.end.y:
			draw_dashed_line(Vector2(r.position.x, ye), Vector2(r.end.x, ye), Color(AMBAR, 0.9), 1.5, 5)
	# altura medida: pontos ligados enquanto houver tom; opacidade pelo nível
	var t := _agora()
	var anterior := Vector2.INF
	for s in _historico:
		var m: float = s[1]
		if is_nan(m):
			anterior = Vector2.INF
			continue
		if oitava_livre:  # sem oitava, desenha na oitava mais próxima do centro
			m -= 12.0 * roundf((m - _centro) / 12.0)
		var p := Vector2(r.end.x - (t - s[0]) / JANELA_S * r.size.x, _y(m))
		var fora := p.y < r.position.y or p.y > r.end.y
		if fora:  # longe demais da nota esperada: fica preso na borda, em vez de sumir
			p.y = clampf(p.y, r.position.y + 2, r.end.y - 2)
		var forca := clampf((float(s[2]) + 50.0) / 30.0, 0.25, 1.0)
		# compara com a nota esperada quando o som foi medido, ou com a que acabara de ser aceita
		# (o jogo aceita a nota no começo; o resto dela, sustentada, também está certo)
		var esp: int = s[3]
		var ace: int = s[4]
		var certo := esp < 0 or _dist(m, esp) * 100.0 <= TOLERANCIA_CENTS \
			or (ace >= 0 and _dist(m, ace) * 100.0 <= TOLERANCIA_CENTS)
		var cor := Color(VERDE if certo else VERMELHO, forca)
		if fora:
			draw_circle(p, 2.2, Color(VERMELHO, forca), true, -1, true)
			anterior = Vector2.INF
			continue
		if anterior != Vector2.INF and p.x - anterior.x < 0.15 / JANELA_S * r.size.x:
			draw_line(anterior, p, cor, 2.5, true)
		else:
			draw_circle(p, 1.8, cor, true, -1, true)
		anterior = p
	draw_rect(r, Color(CREME, 0.2), false, 1)
	draw_string(fonte, Vector2(r.position.x, r.end.y + 12), "-%d s" % int(JANELA_S), HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color(CREME, 0.5))
	draw_string(fonte, Vector2(r.end.x - 30, r.end.y + 12), "agora", HORIZONTAL_ALIGNMENT_RIGHT, 30, 10, Color(CREME, 0.5))
