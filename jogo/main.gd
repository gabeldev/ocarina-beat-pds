extends Node3D
## Cena principal: menu -> jogo. Liga os eventos da Ponte (serviço Python) ao personagem,
## às reações da cena e ao HUD. Os sons saem do serviço Python (ele silencia o microfone).
## Teclas no jogo: ESC = pausa | R = ouvir de novo | T = afinador | S = simular a canção atual (teste sem flauta)
## Visual leve (sem iluminação global, AO e MSAA): automático na bateria; forçar com
## godot --path jogo -- --leve, ou manter o completo na bateria com -- --completo

const POSE_JOGO := {"pos": Vector3(0.8, 0.95, 2.8), "alvo": Vector3(0, 0.45, 0)}
const RAIO_MENU := 4.2

@onready var camera: Camera3D = $Camera
@onready var sol: DirectionalLight3D = $Sol
@onready var hud = $HUD
@onready var menu = $Menu
@onready var reacoes = $Reacoes
@onready var personagem = $Personagem

var _cancoes: Array = []
var _alvo: String = ""
var _modo: String = "livre"
var _conectado := false
var _microfone_ativo := false
var _em_jogo := false
var _angulo_menu := 0.6
var _sem_resposta := false  # o serviço parou de mandar eventos com o microfone ligado
const SILENCIO_SERVICO_MS := 3000  # com o microfone ligado chegam ~20 eventos "nivel" por segundo
const REINICIAR_SERVICO_MS := 8000  # mudo por tanto tempo: o jogo fecha e reabre o serviço que ele abriu
const INTERVALO_RESSINC_MS := 3000  # microfone que não abre: tenta de novo só de tempos em tempos
var _ultima_ressinc_ms := -INTERVALO_RESSINC_MS
var _pid_servidor := -1  # serviço aberto pelo próprio jogo (versão empacotada)


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	if args.has("--leve") or (_na_bateria() and not args.has("--completo")):
		_modo_leve()
	camera.fov = 40
	sol.rotation_degrees = Vector3(-28, 25, 0)  # sol baixo de entardecer
	_posicionar_camera(1.0)

	Ponte.estado.connect(_ao_estado)
	Ponte.cancoes.connect(_ao_cancoes)
	Ponte.nota.connect(func(d): hud.nota(d.nome))
	Ponte.nivel.connect(_ao_nivel)
	Ponte.progresso.connect(func(d): hud.progresso(int(d.tocadas)))
	Ponte.divergencia.connect(_ao_divergencia)
	Ponte.completa.connect(func(d): _celebrar(d.id, "%s completa!" % d.nome); hud.progresso(999))
	Ponte.reconhecida.connect(_ao_reconhecida)
	Ponte.incompleta.connect(func(d): hud.mensagem("Incompleta: %d de %d notas" % [d.tocadas, d.total], "erro"); hud.progresso(0))
	Ponte.erro.connect(func(d): hud.mensagem(d.mensagem, "erro"))
	Ponte.referencia.connect(_ao_referencia)
	Ponte.audio_fim.connect(_ao_audio_fim)
	Ponte.ganho.connect(func(d): hud.mensagem("Ajustando o microfone (%d%%)" % roundi(float(d.volume) * 100), "info"))

	menu.aprender.connect(_iniciar_aprender)
	menu.livre.connect(_iniciar_livre)
	menu.continuar.connect(func(): hud.visible = true)
	menu.ouvir_de_novo.connect(func(): hud.visible = true; _ouvir())
	menu.menu_inicial.connect(_voltar_ao_menu)
	menu.ritmo.connect(func(exigir): Ponte.enviar("ritmo", {"ativo": exigir}))
	menu.oitava.connect(_trocar_oitava)
	menu.dificuldade.connect(_trocar_dificuldade)
	hud.visible = false
	hud.titulo("Aguardando o serviço Python…")
	_abrir_servidor()
	_pedir_estado()


## Na versão empacotada o serviço Python fica em servidor/, ao lado do executável: o jogo o abre
## sozinho e o fecha ao sair. No editor (ou sem a pasta), o serviço é aberto à mão no terminal.
func _abrir_servidor() -> void:
	if OS.has_feature("editor"):
		return
	var base := OS.get_executable_path().get_base_dir()
	var exe := base.path_join("servidor").path_join("ocarina-servidor" + (".exe" if OS.get_name() == "Windows" else ""))
	if not FileAccess.file_exists(exe):
		return
	_pid_servidor = OS.create_process(exe, ["--repertorio", base.path_join("repertorio"),
		"--eventos", str(Ponte.porta_eventos), "--comandos", str(Ponte.porta_comandos)])
	await get_tree().create_timer(8.0).timeout  # numpy e scipy levam alguns segundos para carregar
	if not _conectado and _pid_servidor > 0 and not OS.is_process_running(_pid_servidor):
		hud.titulo("O serviço de áudio não abriu: veja servidor/servidor.log")


func _exit_tree() -> void:
	if _pid_servidor > 0 and OS.is_process_running(_pid_servidor):
		Ponte.enviar("sair")
		OS.kill(_pid_servidor)


## Linux: alguma fonte de energia externa (carregador) desligada? Sem a informação, supõe tomada.
func _na_bateria() -> bool:
	var dir := DirAccess.open("/sys/class/power_supply")
	if dir == null:
		return false
	var tem_externa := false
	for nome in dir.get_directories():
		var tipo := FileAccess.get_file_as_string("/sys/class/power_supply/%s/type" % nome).strip_edges()
		if tipo in ["Mains", "USB", "USB_C", "USB_PD"]:
			var online := FileAccess.get_file_as_string("/sys/class/power_supply/%s/online" % nome).strip_edges()
			if online == "1":
				return false
			tem_externa = tem_externa or online == "0"
	return tem_externa


## Desliga os efeitos mais caros da GPU (o visual completo mal passa de 60 FPS numa RTX 3050
## na tomada; na bateria cai e a imagem trava). O reconhecimento (no Python) não muda.
func _modo_leve() -> void:
	var env: Environment = $Ambiente.environment
	env.sdfgi_enabled = false
	env.ssil_enabled = false
	env.ssao_enabled = false
	get_viewport().msaa_3d = Viewport.MSAA_DISABLED
	RenderingServer.directional_soft_shadow_filter_set_quality(RenderingServer.SHADOW_QUALITY_SOFT_LOW)
	RenderingServer.positional_soft_shadow_filter_set_quality(RenderingServer.SHADOW_QUALITY_SOFT_LOW)
	print("Visual leve ligado")


func _trocar_dificuldade(facil: bool) -> void:
	Ponte.enviar("dificuldade", {"nivel": "facil" if facil else "dificil"})
	hud.definir_facil(facil)
	_atualizar_modo()  # a sequência mostrada muda (música inteira ou só o trecho)


func _trocar_oitava(livre: bool) -> void:
	Ponte.enviar("oitava", {"livre": livre})
	hud.definir_oitava_livre(livre)


func _pedir_estado() -> void:
	# o serviço só anuncia o estado ao subir; pedimos até ele responder
	if _conectado:
		return
	Ponte.enviar("estado")
	Ponte.enviar("cancoes")
	await get_tree().create_timer(1.0).timeout
	_pedir_estado()


# ---------- câmera: gira devagar no menu, vai para a pose de jogo ao começar ----------
func _process(dt: float) -> void:
	if not _em_jogo:
		_angulo_menu += dt * 0.06
	_vigiar_servico()
	_posicionar_camera(1.0 - exp(-dt * 2.5))


func _posicionar_camera(peso: float) -> void:
	var pos: Vector3
	var alvo: Vector3
	if _em_jogo:
		pos = POSE_JOGO.pos
		alvo = POSE_JOGO.alvo
	else:
		pos = Vector3(sin(_angulo_menu) * RAIO_MENU, 1.6, cos(_angulo_menu) * RAIO_MENU)
		alvo = Vector3(0, 0.8, 0)
	var destino := Transform3D(Basis(), pos).looking_at(alvo)
	camera.global_transform = camera.global_transform.interpolate_with(destino, peso)


# ---------- fluxo de jogo ----------
func _comecar() -> void:
	_em_jogo = true
	hud.visible = true
	if menu.usar_microfone and not _microfone_ativo:
		Ponte.enviar("microfone")
	elif not menu.usar_microfone:
		Ponte.enviar("parar")


func _iniciar_aprender(id: String) -> void:
	Ponte.enviar("aprender", {"id": id})
	_alvo = id
	_modo = "aprender"
	_atualizar_modo()
	_comecar()
	await get_tree().create_timer(0.6).timeout  # deixa a câmera chegar
	_ouvir()


func _iniciar_livre() -> void:
	Ponte.enviar("livre")
	_modo = "livre"
	_atualizar_modo()
	_comecar()
	if menu.usar_microfone:
		hud.mensagem("Toque uma canção na flauta", "info")
	else:
		hud.mensagem("Demonstração: tocando uma canção…", "info")
		await get_tree().create_timer(1.0).timeout
		Ponte.enviar("simular", {"id": _cancoes.pick_random().id, "bpm": 100})


func _ouvir() -> void:
	if _modo != "aprender" or _alvo == "":
		return
	hud.mensagem("Ouça a canção…", "info")
	Ponte.enviar("ouvir", {"id": _alvo, "bpm": 100})


func _ao_referencia(d: Dictionary) -> void:
	hud.destacar_referencia(int(d.indice))
	hud.nota(d.nome)


func _ao_reconhecida(d: Dictionary) -> void:
	_celebrar(d.id, "%s!" % d.nome)
	# a canção reconhecida vai tocar inteira: mostra as notas dela acendendo
	var c := _cancao(d.id)
	if not c.is_empty():
		hud.sequencia(c.notas, false)


func _ao_audio_fim(d: Dictionary) -> void:
	if d.som == "cancao":
		hud.destacar_referencia(-1)
		hud.silencio()
		_atualizar_modo()  # volta ao histórico do modo livre
		return
	if d.som != "referencia":
		return
	hud.destacar_referencia(-1)
	hud.silencio()
	if menu.usar_microfone:
		hud.mensagem("Sua vez!", "ok")
	else:
		hud.mensagem("Demonstração: tocando…", "info")
		Ponte.enviar("simular", {"id": _alvo, "bpm": 100})


func _voltar_ao_menu() -> void:
	_em_jogo = false
	hud.visible = false
	Ponte.enviar("parar")


func _unhandled_key_input(ev: InputEvent) -> void:
	if not (ev is InputEventKey and ev.pressed and not ev.echo) or not _em_jogo:
		return
	match ev.keycode:
		KEY_ESCAPE:
			hud.visible = false
			menu.mostrar("pausa")
		KEY_R: _ouvir()
		KEY_T: hud.alternar_afinador()
		KEY_S: Ponte.enviar("simular", {"id": _alvo if _alvo != "" else _cancoes[0].id, "bpm": 100})


# ---------- eventos do serviço ----------
func _cancao(id: String) -> Dictionary:
	for c in _cancoes:
		if c.id == id:
			return c
	return {}


func _ao_cancoes(d: Dictionary) -> void:
	_cancoes = d.lista
	print("Canções recebidas: %d" % _cancoes.size())
	menu.definir_cancoes(_cancoes)
	hud.ajuda("ESC menu · R ouvir de novo · T afinador")
	_atualizar_modo()


func _ao_estado(d: Dictionary) -> void:
	_conectado = true
	if _cancoes.is_empty():
		# o serviço aberto pelo jogo anuncia o estado ao subir, antes de ter visto o pedido da lista
		Ponte.enviar("cancoes")
	_microfone_ativo = d.get("microfone", false)
	if _em_jogo and _fora_de_sincronia(d) and Time.get_ticks_msec() - _ultima_ressinc_ms >= INTERVALO_RESSINC_MS:
		_ultima_ressinc_ms = Time.get_ticks_msec()
		_ressincronizar()
		return
	menu.definir_aprendidas(d.aprendidas)
	menu.definir_ritmo(d.get("ritmo", false))
	menu.definir_oitava(d.get("oitava_livre", false))
	hud.definir_oitava_livre(menu.oitava_livre)
	menu.definir_dificuldade(d.get("dificuldade", "dificil") == "facil")
	hud.definir_facil(menu.facil)


## O serviço reiniciado volta ao modo livre, sem microfone e sem a opção de ritmo; o jogo
## percebe pelo "estado" que ele anuncia ao subir e manda de novo o que estava em uso.
func _fora_de_sincronia(d: Dictionary) -> bool:
	if d.get("modo", "") != _modo or bool(d.get("ritmo", false)) != menu.exigir_ritmo \
			or bool(d.get("oitava_livre", false)) != menu.oitava_livre \
			or (d.get("dificuldade", "dificil") == "facil") != menu.facil:
		return true
	if _modo == "aprender" and d.get("alvo") != _alvo:
		return true
	return menu.usar_microfone and not d.get("microfone", false)


func _ressincronizar() -> void:
	if _modo == "aprender":
		Ponte.enviar("aprender", {"id": _alvo})
	else:
		Ponte.enviar("livre")
	Ponte.enviar("ritmo", {"ativo": menu.exigir_ritmo})
	Ponte.enviar("oitava", {"livre": menu.oitava_livre})
	Ponte.enviar("dificuldade", {"nivel": "facil" if menu.facil else "dificil"})
	if menu.usar_microfone:
		Ponte.enviar("microfone")
	hud.mensagem("Serviço Python reconectado", "info")
	Ponte.enviar("estado")


## Com o microfone ligado o serviço manda eventos o tempo todo; se eles param, avisa na tela
## e volta a pedir o estado até o serviço responder (o reinício é tratado em _ao_estado).
func _vigiar_servico() -> void:
	if not (_em_jogo and _microfone_ativo and menu.usar_microfone) or Ponte.ultimo_contato_ms < 0:
		return
	var mudo_ms := Time.get_ticks_msec() - Ponte.ultimo_contato_ms
	var parado := mudo_ms > SILENCIO_SERVICO_MS
	if parado and not _sem_resposta:
		_sem_resposta = true
		if _pid_servidor > 0:
			hud.mensagem("Serviço de áudio sem resposta: aguarde…", "erro")
		else:  # no editor o serviço é aberto à mão
			hud.mensagem("Sem resposta do serviço Python: reinicie-o no terminal", "erro")
		_conectado = false
		_pedir_estado()
	elif parado and _pid_servidor > 0 and mudo_ms > REINICIAR_SERVICO_MS:
		_reiniciar_servidor()
	elif not parado and _sem_resposta:
		_sem_resposta = false


## O serviço que o jogo abriu travou ou fechou: fecha e abre de novo. Ao subir, ele anuncia o
## estado, e _ao_estado manda de novo o modo, a canção, a dificuldade e o microfone.
func _reiniciar_servidor() -> void:
	hud.mensagem("Reiniciando o serviço de áudio…", "info")
	if OS.is_process_running(_pid_servidor):
		OS.kill(_pid_servidor)
	_pid_servidor = -1
	Ponte.ultimo_contato_ms = Time.get_ticks_msec() + 10000  # o novo leva alguns segundos para subir (numpy, scipy)
	_abrir_servidor()


func _atualizar_modo() -> void:
	var c := _cancao(_alvo)
	if _modo == "aprender" and not c.is_empty():
		hud.titulo("Aprender · %s" % c.nome)
		# difícil: a música inteira; fácil: o trecho que identifica a canção
		hud.sequencia(c.notas if not menu.facil else c.notas.slice(0, int(c.reconhecer_primeiras)))
	else:
		hud.titulo("Tocar livre")
		hud.sequencia([])


func _ao_nivel(d: Dictionary) -> void:
	# medidor: -60 dBFS (silêncio) a -15 dBFS (forte)
	hud.nivel(clampf((float(d.dbfs) + 60.0) / 45.0, 0.0, 1.0))
	hud.afinar(d.midi, float(d.dbfs))
	if d.nome == null:
		hud.silencio()
	else:
		personagem.som()


func _ao_divergencia(d: Dictionary) -> void:
	var txt := "Esperava %s, tocou %s" % [_nome_da_nota(d.esperada), _nome_da_nota(d.tocada)]
	if d.motivo == "ritmo":
		txt = "Ritmo diferente na nota %d" % (int(d.posicao) + 1)
	hud.mensagem(txt, "erro")
	hud.progresso(0)


## "D6" -> "RÉ6"; sem oitava ou no fácil, só "RÉ" (ali a oitava é a de referência ou a do tom transposto).
func _nome_da_nota(nome: String) -> String:
	var pt: String = hud._solfejo(nome)
	return pt if menu.oitava_livre or menu.facil else pt + nome.lstrip("ABCDEFG#")


func _celebrar(id: String, txt: String) -> void:
	hud.mensagem(txt, "ok")
	personagem.sucesso()
	reacoes.reagir(id)
