
'*****************************************************************************************
' TEST HARNESS, added by cab/make_lab.py. Never part of the released script.
' Runs VBScript sent by bmlab.py, keeps balls in play, makes timed flipper shots.
'*****************************************************************************************
Const LabDir = "/tmp/bmlab/"
Dim LabMission : LabMission = 0	'keep this mission selected
Dim LabTrace : LabTrace = 0		'log the position of LabBall this many ticks
Dim LabSeq, LabTicks, LabOut, LabEvents, LabFso, LabBlock, LabSaves
LabSeq = 1 : LabTicks = 0 : LabOut = "" : LabEvents = "" : LabBlock = False : LabSaves = 0
Set LabFso = CreateObject("Scripting.FileSystemObject")

Dim qb	'for scripts sent from outside

Sub Out(x)
	LabOut = LabOut & x & vbLf
End Sub

Sub LabEvent(x)		'called by WriteToLog and SwitchWasHit
	If Len(LabEvents) < 60000 Then LabEvents = LabEvents & GameTime & " " & x & vbLf
End Sub

Sub Lab_Tick		'from GameTimer, every 10 ms
	LabTicks = LabTicks + 1
	If LabBlock Then Lab_Blockers
	Lab_Flip
	If LabMini Then Lab_MiniFlip
	If LabMission > 0 And CurrentMission = 0 And MissionSelect <> LabMission Then Next_MissionSelect
	If LabTrace > 0 Then
		LabTrace = LabTrace - 1
		If Not LabBall Is Nothing Then LabEvent "lab-trace " & Round(LabBall.x) & "," & Round(LabBall.y) & "," & Round(LabBall.z)
	End If
	If LabUpper > 0 Or LabUpperUp > 0 Then Lab_UpperFlip
	If LabGun >= 0 And Not IsEmpty(BallInGun) Then		'fire when the gun points at LabGun (a GPos value)
		If Abs(GPos - LabGun) < .7 Then LabEvent "lab-gun " & GPos : LabGun = -1 : ShootGun True
	End If
	If LabTicks Mod 3 = 0 Then Lab_Command
End Sub

Sub Lab_Command
	Dim f, code
	If Not LabFso.FileExists(LabDir & "cmd" & LabSeq) Then Exit Sub
	Set f = LabFso.OpenTextFile(LabDir & "cmd" & LabSeq, 1)
	code = f.ReadAll
	f.Close
	LabOut = ""
	On Error Resume Next
	ExecuteGlobal code
	If Err.Number <> 0 Then Out "ERROR " & Err.Number & " " & Err.Description
	On Error Goto 0
	Set f = LabFso.OpenTextFile(LabDir & "out" & LabSeq, 2, True)
	f.Write LabOut & "END" & vbLf
	f.Close
	LabSeq = LabSeq + 1
End Sub

Sub Lab_Put(b, x, y, vx, vy)
	b.x = x : b.y = y : b.velx = vx : b.vely = vy : b.velz = 0
	b.angmomx = 0 : b.angmomy = 0 : b.angmomz = 0
End Sub

' Virtual walls: nothing drains through the middle or the outlanes
Sub Lab_Blockers
	Dim b
	For Each b In GetBalls
		If b.z > 0 And b.z < 80 Then
			If b.x > 370 And b.x < 510 And b.y > 1975 And b.y < 2150 Then
				Lab_Put b, 438, 1970, 8 * Rnd - 4, -22 : LabSaves = LabSaves + 1 : LabEvent "lab-save middle"
			ElseIf b.x < 95 And b.y > 1690 And b.y < 1850 And b.vely > 0 Then
				Lab_Put b, 130, 1560, 0, 5 : LabSaves = LabSaves + 1 : LabEvent "lab-save left"
			ElseIf b.x > 790 And b.x < 870 And b.y > 1640 And b.y < 1750 And b.vely > 0 Then
				Lab_Put b, 749, 1560, 0, 5 : LabSaves = LabSaves + 1 : LabEvent "lab-save right"
			End If
		End If
	Next
End Sub

' Timed shot: the ball rests on the raised flipper, the flipper is released, and flips when the ball has rolled
' to LabPos along the flipper (0 = pivot, 1 = tip).
Dim LabState, LabT, LabBall, LabPos, LabKey, LabFlipper, LabResult
LabState = 0 : LabResult = ""

Sub Lab_Shot(b, side, pos)
	Dim d, a
	Set LabBall = b : LabPos = pos
	If side = "L" Then
		Set LabFlipper = LeftFlipper : LabKey = LeftFlipperKey : d = 1
	Else
		Set LabFlipper = RightFlipper : LabKey = RightFlipperKey : d = -1
	End If
	Table1_KeyDown LabKey
	LabState = 1 : LabT = GameTime : LabResult = ""
End Sub

Function Lab_Along(b)	'position of the ball along the resting flipper
	Dim a, l
	a = LabFlipper.startangle * 3.14159265 / 180
	Lab_Along = ((b.x - LabFlipper.x) * Sin(a) - (b.y - LabFlipper.y) * Cos(a)) / LabFlipper.length
End Function

Sub Lab_Flip
	Dim a, d, t
	If LabState = 0 Then Exit Sub
	t = GameTime - LabT
	Select Case LabState
		Case 1	'flipper is up: put the ball on it
			If t > 120 Then
				a = LabFlipper.endangle * 3.14159265 / 180
				d = 1 : If LabFlipper.startangle < 0 Then d = -1
				LabBall.z = 25
				Lab_Put LabBall, LabFlipper.x + 45 * Sin(a) - d * 46 * Cos(a), LabFlipper.y - 45 * Cos(a) - 46 * Abs(Sin(a)), 0, 0
				LabState = 2 : LabT = GameTime
			End If
		Case 2	'let it settle, then release the flipper
			If t > 900 Then Table1_KeyUp LabKey : LabState = 3 : LabT = GameTime
		Case 3
			If Lab_Along(LabBall) >= LabPos Then
				Table1_KeyDown LabKey
				LabEvent "lab-flip " & Round(Lab_Along(LabBall), 3)
				LabState = 4 : LabT = GameTime
			ElseIf t > 3000 Then
				LabEvent "lab-flip timeout " & Round(LabBall.x) & "," & Round(LabBall.y)
				LabResult = "timeout" : LabState = 0
			End If
		Case 4
			If t > 80 Then
				LabResult = Round(LabBall.velx, 2) & " " & Round(LabBall.vely, 2)
				LabEvent "lab-vel " & LabResult
				LabState = 5
			End If
		Case 5
			If t > 200 Then Table1_KeyUp LabKey : LabState = 0
	End Select
End Sub

' Plays the lower playfield (under the hatch): flips when a ball is on one of the small flippers.
Dim LabGun : LabGun = -1
Dim LabMini, LabMiniL, LabMiniR
LabMini = False : LabMiniL = 0 : LabMiniR = 0

Sub Lab_MiniFlip
	Dim b
	If LabMiniL > 0 Then LabMiniL = LabMiniL - 1 : If LabMiniL = 25 Then Table1_KeyUp LeftFlipperKey
	If LabMiniR > 0 Then LabMiniR = LabMiniR - 1 : If LabMiniR = 25 Then Table1_KeyUp RightFlipperKey
	For Each b In GetBalls
		If LabBlock And bFlippersEnabled And b.z < -10 And b.y > 1665 And b.y < 1740 And b.vely > 0 Then
			b.vely = -16 - 6 * Rnd : b.velx = 6 * Rnd - 3 : LabSaves = LabSaves + 1 : LabEvent "lab-save lower"
		End If
		If b.z < -10 And b.y > 1575 And b.y < 1660 And b.vely > -2 Then
			If LabMiniL = 0 And b.x > 335 And b.x < 396 And Rnd < .25 Then Table1_KeyDown LeftFlipperKey : LabMiniL = 40 : LabEvent "lab-mini L " & Round(b.x)
			If LabMiniR = 0 And b.x > 462 And b.x < 524 And Rnd < .25 Then Table1_KeyDown RightFlipperKey : LabMiniR = 40 : LabEvent "lab-mini R " & Round(b.x)
		End If
	Next
End Sub

' Upper left flipper: flips once when a ball coming down the left side passes y = LabUpper (0 = off).
Dim LabUpper, LabUpperUp
LabUpper = 0 : LabUpperUp = 0

Sub Lab_UpperFlip
	Dim b
	If LabUpperUp > 0 Then
		LabUpperUp = LabUpperUp - 1
		If LabUpperUp = 0 Then Table1_KeyUp LeftFlipperKey
		Exit Sub
	End If
	For Each b In GetBalls
		If LabState = 0 And b.z > 0 And b.z < 60 And b.x < 190 And b.y > LabUpper - 120 And b.y < LabUpper + 60 And b.vely > 1 Then
			LabEvent "lab-track " & Round(b.x) & "," & Round(b.y) & " v " & Round(b.velx, 1) & "," & Round(b.vely, 1)
			If b.y + b.vely / 2 >= LabUpper Then
				Table1_KeyDown LeftFlipperKey
				LabEvent "lab-upper " & LabUpper & " at " & Round(b.x) & "," & Round(b.y) & " v " & Round(b.velx, 1) & "," & Round(b.vely, 1)
				LabUpper = 0 : LabUpperUp = 15 : Exit Sub
			End If
		End If
	Next
End Sub
